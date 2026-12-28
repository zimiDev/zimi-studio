"""Claude integration tests. No live Claude session: the CLI is a fixture script."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from studio import claude_bridge as bridge
from studio import engine as e
from studio import mcp_server, telemetry, timeline

ROOT = Path(__file__).resolve().parents[1]
JOB = 'abcdef012345'


def rows(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()] if Path(path).exists() else []


def make_video(path):
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x120:rate=30', '-t', '3',
                    '-pix_fmt', 'yuv420p', str(path)], check=True)


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg missing')
class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.inp, self.proj = self.root / 'input', self.root / 'projects'
        self.inp.mkdir()
        self.proj.mkdir()
        make_video(self.inp / 'foo.mp4')
        p = patch.multiple(e, INPUT=self.inp, PROJECTS=self.proj, CACHE=self.proj / '.cache')
        p.start()
        self.addCleanup(p.stop)
        self.events = self.proj / JOB / 'events.jsonl'

    def hook(self, **payload):
        e.job_dir(JOB)
        with patch.dict(os.environ, {'ZIMI_EVENT_FILE': str(self.events)}), \
                patch.object(sys, 'stdin', io.StringIO(json.dumps(payload))):
            telemetry.main()


class McpTests(Temp):
    def rpc(self, *messages, env=None):
        out = io.StringIO()
        env = {'ZIMI_JOB': JOB, **(env or {})}
        mcp_server.serve(io.StringIO(''.join(json.dumps(m) + '\n' for m in messages)), out, env=env)
        return [json.loads(x) for x in out.getvalue().splitlines()]

    def server(self, **env):
        return mcp_server.Server(JOB, env)

    def call(self, server, name, args=None, meta=None):
        r = server.call(name, args or {}, meta)
        text = r['content'][0]['text']
        return r['isError'], (text if r['isError'] else (json.loads(text) if text[0] in '{[' else text))

    def test_protocol_and_schemas(self):
        replies = self.rpc({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05'}},
                           {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                           {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
                           {'jsonrpc': '2.0', 'id': 3, 'method': 'ping'},
                           {'jsonrpc': '2.0', 'id': 4, 'method': 'nope'})
        self.assertEqual([r['id'] for r in replies], [1, 2, 3, 4])
        self.assertEqual(replies[0]['result']['protocolVersion'], '2024-11-05')
        self.assertEqual(replies[0]['result']['serverInfo']['name'], 'zimi')
        self.assertEqual(replies[3]['error']['code'], -32601)
        tools = replies[1]['result']['tools']
        names = [t['name'] for t in tools]
        self.assertEqual(len(names), len(set(names)))
        self.assertLessEqual(set(timeline.OPS), set(names))
        for t in tools:
            s = t['inputSchema']
            self.assertEqual((s['type'], s['additionalProperties']), ('object', False), t['name'])
            self.assertLessEqual(set(s['required']), set(s['properties']), t['name'])
        out = io.StringIO()
        mcp_server.serve(io.StringIO('not json\n'), out, job=JOB, env={})
        self.assertEqual(json.loads(out.getvalue())['error']['code'], -32700)
        with self.assertRaises(ValueError):
            mcp_server.Server('../etc', {})

    def test_edits_attribution_and_errors(self):
        s = self.server()
        self.assertFalse(self.call(s, 'create_timeline', {'format': '9:16'})[0])
        self.hook(hook_event_name='PreToolUse', tool_name='mcp__zimi__add_clip', tool_use_id='toolu_1',
                  agent_id='a1', agent_type='editor', tool_input={})
        err, res = self.call(s, 'add_clip', {'file': 'foo.mp4', 'in': 0, 'out': 2})
        self.assertFalse(err, res)
        self.assertEqual(timeline.load(JOB)['tracks']['video'][0]['origin'], 'claude')
        ev = [r for r in rows(self.events) if r['action'] == 'timeline.op'][-1]
        self.assertEqual((ev['origin'], ev['agent'], ev['agent_id'], ev['attribution']), ('claude', 'editor', 'a1', 'hook'))
        # exact match by tool-use id wins over FIFO order
        for i, agent in (('toolu_2', 'motion'), ('toolu_3', 'captions')):
            self.hook(hook_event_name='PreToolUse', tool_name='mcp__zimi__add_text', tool_use_id=i, agent_id=i, agent_type=agent)
        self.call(s, 'add_text', {'text': 'Hi', 'start': 0}, {'claudecode/toolUseId': 'toolu_3'})
        ev = rows(self.events)[-1]
        self.assertEqual((ev['agent'], ev['attribution']), ('captions', 'meta'))
        # no hook record -> honest fallback
        self.call(s, 'set_meta', {'cta': 'Go'})
        ev = rows(self.events)[-1]
        self.assertEqual((ev['agent'], ev['agent_id'], ev['attribution']), ('director', 'main', 'unverified'))
        version = timeline.load(JOB)['version']
        for name, args in (('add_clip', {'file': 'foo.mp4', 'in': 0, 'out': 99}), ('add_clip', {'file': '../x', 'in': 0, 'out': 1}),
                           ('trim_clip', {'id': 'v_000000'}), ('add_clip', {'file': 'foo.mp4', 'in': 0, 'out': 1, 'path': '/x'}),
                           ('set_speed', {'id': timeline.load(JOB)['tracks']['video'][0]['id']}), ('bogus', {}),
                           ('set_captions', {'items': []})):
            err, message = self.call(s, name, args)
            self.assertTrue(err, name)
            self.assertNotIn(str(self.root), message)
        self.assertEqual(timeline.load(JOB)['version'], version)
        self.assertEqual(e.append_event.__name__, 'append_event')  # tagging wrapper restored

    def test_file_selection_and_transcript_consent(self):
        shutil.copy(self.inp / 'foo.mp4', self.inp / 'other.mp4')
        s = self.server(ZIMI_FILES='["foo.mp4"]')
        self.call(s, 'create_timeline')
        self.assertEqual([m['name'] for m in self.call(s, 'list_media')[1]], ['foo.mp4'])
        self.assertIn('not selected', self.call(s, 'add_clip', {'file': 'other.mp4', 'in': 0, 'out': 1})[1])
        self.assertIn('consent', self.call(s, 'get_transcript', {'file': 'foo.mp4'})[1])
        self.assertEqual(self.call(s, 'request_preview_render')[1], 'queued; worker renders after agents finish')
        self.assertTrue((self.proj / JOB / 'render-request.json').is_file())
        self.assertFalse(self.call(s, 'list_styles', {'id': 'talking-head'})[0])
        self.assertFalse(self.call(s, 'list_presets')[0])

    def test_cached_transcript_with_consent(self):
        from studio import analysis
        e.CACHE.mkdir(parents=True)
        (e.CACHE / (analysis.media_key('foo.mp4') + '.small.en.transcript.json')).write_text(json.dumps(
            {'language': 'en', 'segments': [{'start': 0, 'end': 1, 'text': 'hello', 'words': []}]}))
        err, result = self.call(self.server(ZIMI_ALLOW_TRANSCRIPT='1'), 'get_transcript', {'file': 'foo.mp4'})
        self.assertFalse(err, result)
        self.assertEqual(result['segments'][0]['text'], 'hello')
        err, result = self.call(self.server(), 'get_analysis', {'file': 'foo.mp4'})
        self.assertFalse(err, result)
        self.assertIn('silences', result)


class TelemetryTests(Temp):
    def test_sanitizes(self):
        secret = 'SECRET-VALUE'
        self.hook(hook_event_name='PreToolUse', tool_name='mcp__zimi__set_captions', agent_type='captions', agent_id='a',
                  transcript_path=secret, prompt=secret,
                  tool_input={'items': [{'text': secret}], 'style': 'clean', 'evil': secret, 'text': 'x\x1b\n' + 'y' * 200})
        self.hook(hook_event_name='PostToolUse', tool_name='mcp__zimi__add_text', tool_use_id='t1', duration_ms=12,
                  tool_response=secret, tool_input={'start': 1.23456})
        self.hook(hook_event_name='PostToolUseFailure', tool_name='Agent', error=secret, tool_input={'prompt': secret})
        self.hook(hook_event_name='SubagentStop', agent_id='a', agent_type='motion', last_assistant_message=secret,
                  agent_transcript_path=secret)
        self.hook(hook_event_name='Notification', notification_type='idle_prompt', message=secret)
        text = self.events.read_text() + (self.proj / JOB / 'actors.jsonl').read_text()
        self.assertNotIn(secret, text)
        r = rows(self.events)
        self.assertEqual(r[0]['args']['items_count'], 1)
        self.assertEqual(len(r[0]['args']['text']), 80)
        self.assertNotIn('evil', r[0]['args'])
        self.assertEqual((r[1]['args']['start'], r[1]['duration_ms'], r[1]['tool_use_id']), (1.235, 12, 't1'))
        self.assertNotIn('args', r[2])
        self.assertEqual(r[3]['action'], 'agent.finished')
        self.assertEqual(r[4]['notification_type'], 'idle_prompt')

    def test_rejects_paths_and_symlinks(self):
        e.job_dir(JOB)
        target = self.root / 'target'
        target.write_text('')
        self.events.symlink_to(target)
        self.hook(hook_event_name='Stop')
        self.assertEqual(target.read_text(), '')
        for bad in (str(self.root / 'events.jsonl'), str(self.proj / 'nothex' / 'events.jsonl'), str(target), ''):
            self.assertIsNone(telemetry.event_path(bad))

    def test_hook_process_never_fails(self):
        for data in ('garbage', '[1]', ''):
            p = subprocess.run([sys.executable, '-m', 'studio.telemetry'], input=data, text=True, cwd=ROOT,
                               capture_output=True, env={**os.environ, 'ZIMI_EVENT_FILE': str(self.events)})
            self.assertEqual((p.returncode, p.stdout), (0, ''))


FAKE = '''#!{python}
import io, json, os, sys, time
sys.path.insert(0, {root!r})
from pathlib import Path
from studio import engine as e, mcp_server, telemetry
events = Path(os.environ['ZIMI_EVENT_FILE'])
e.PROJECTS = events.parent.parent
e.INPUT = Path({inp!r})
prompt = sys.stdin.read()
(events.parent / 'fake-argv.json').write_text(json.dumps({{'argv': sys.argv[1:], 'prompt': prompt,
    'env': {{k: v for k, v in os.environ.items() if k.startswith(('ZIMI_', 'ANTHROPIC_'))}}}}))
def out(x): print(json.dumps(x), flush=True)
mode = {mode!r}
if mode == 'hang': time.sleep(60)
out({{'type': 'system', 'subtype': 'init', 'session_id': 's1', 'tools': ['Agent'],
     'mcp_servers': [{{'name': 'zimi', 'status': 'failed' if mode == 'nomcp' else 'connected'}}]}})
out({{'type': 'assistant', 'parent_tool_use_id': None, 'message': {{'content': [
    {{'type': 'tool_use', 'id': 'toolu_a', 'name': 'Agent', 'input': {{'subagent_type': 'editor', 'description': 'cut', 'prompt': 'p'}}}}]}}}})
if mode in ('ok', 'error'):
    sys.stdin = io.StringIO(json.dumps({{'hook_event_name': 'PreToolUse', 'tool_name': 'mcp__zimi__add_clip',
        'tool_use_id': 'toolu_b', 'agent_id': 'ed1', 'agent_type': 'editor'}}))
    telemetry.main()
    r = mcp_server.Server(os.environ['ZIMI_JOB']).call('add_clip', {{'file': 'foo.mp4', 'in': 0, 'out': 2}})
    assert not r['isError'], r
    out({{'type': 'assistant', 'parent_tool_use_id': 'toolu_a', 'message': {{'content': [
        {{'type': 'tool_use', 'id': 'toolu_b', 'name': 'mcp__zimi__add_clip', 'input': {{}}}}]}}}})
out({{'type': 'result', 'subtype': 'error_max_turns' if mode == 'error' else 'success', 'is_error': mode == 'error',
     'num_turns': 3, 'total_cost_usd': 0.01, 'permission_denials': []}})
'''


class BridgeTests(Temp):
    REQUEST = {'consent': True, 'files': ['foo.mp4'], 'brief': 'test', 'style': 'auto', 'format': '9:16',
               'duration': 5, 'language': 'en'}

    def fake(self, mode):
        path = self.root / f'claude-{mode}'
        path.write_text(FAKE.format(python=sys.executable, root=str(ROOT), inp=str(self.inp), mode=mode))
        path.chmod(0o700)
        return str(path)

    def test_run(self):
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'k'}):
            summary = bridge.run_agents(JOB, self.REQUEST, executable=self.fake('ok'))
        self.assertEqual((summary['clips'], summary['agents'], summary['claude_edits']), (1, ['editor'], 1))
        self.assertEqual(summary['subagent_tool_calls'], {'editor': 1})
        actions = [r['action'] for r in rows(self.events)]
        for a in ('timeline.created', 'claude.requested', 'claude.connected', 'agent.delegated', 'timeline.op', 'claude.result'):
            self.assertIn(a, actions)
        seen = json.loads((self.proj / JOB / 'fake-argv.json').read_text())
        argv = seen['argv']
        self.assertNotIn('ANTHROPIC_API_KEY', seen['env'])
        self.assertEqual(seen['env']['ZIMI_ALLOW_TRANSCRIPT'], '0')
        self.assertIn('foo.mp4', seen['prompt'])
        for flag, value in (('--tools', 'Agent'), ('--permission-mode', 'dontAsk'), ('--max-budget-usd', '3'),
                            ('--max-turns', '40'), ('--setting-sources', 'project')):
            self.assertEqual(argv[argv.index(flag) + 1], value)
        self.assertIn('mcp__zimi__add_clip', argv[argv.index('--allowedTools') + 1].split(','))
        self.assertIn('--strict-mcp-config', argv)
        saved = (self.proj / JOB / 'claude-session.json').read_text()
        self.assertNotIn('brief', saved)

    def test_failures(self):
        for mode, message in (('noedit', 'without a valid edit'), ('nomcp', 'MCP server'), ('error', 'error_max_turns')):
            with self.subTest(mode), self.assertRaisesRegex(RuntimeError, message):
                shutil.rmtree(self.proj / JOB, ignore_errors=True)
                bridge.run_agents(JOB, self.REQUEST, executable=self.fake(mode))

    def test_cancel_and_timeout(self):
        cancel = threading.Event()
        threading.Timer(0.5, cancel.set).start()
        with self.assertRaisesRegex(RuntimeError, 'cancelled'):
            bridge.run_agents(JOB, self.REQUEST, cancel_event=cancel, executable=self.fake('hang'))
        with self.assertRaisesRegex(RuntimeError, 'timed out'):
            bridge.run_agents(JOB, {**self.REQUEST, 'timeout': 0.5}, executable=self.fake('hang'))

    def test_consent_and_missing_cli(self):
        with self.assertRaisesRegex(RuntimeError, 'consent'):
            bridge.run_agents(JOB, {**self.REQUEST, 'consent': 'yes'})
        with patch.object(bridge.shutil, 'which', return_value=None), self.assertRaisesRegex(RuntimeError, 'not installed'):
            bridge.run_agents(JOB, self.REQUEST)
        self.assertFalse((self.proj / JOB).exists())


class McpProcessTest(unittest.TestCase):
    def test_subprocess_smoke(self):
        job = uuid.uuid4().hex[:12]
        folder = ROOT / 'projects' / job
        self.addCleanup(shutil.rmtree, folder, True)
        messages = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}},
                    {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'create_timeline', 'arguments': {}}}]
        p = subprocess.run([sys.executable, '-m', 'studio.mcp_server'], cwd=ROOT, capture_output=True, text=True, timeout=30,
                           input=''.join(json.dumps(m) + '\n' for m in messages), env={**os.environ, 'ZIMI_JOB': job})
        self.assertEqual(p.returncode, 0, p.stderr)
        replies = [json.loads(x) for x in p.stdout.splitlines()]
        self.assertFalse(replies[1]['result']['isError'], replies[1])
        self.assertTrue((folder / 'timeline.json').is_file())


def frontmatter(path):
    text = path.read_text(encoding='utf-8')
    block = re.match(r'---\n(.*?)\n---\n', text, re.S)
    assert block, path
    data, key = {}, None
    for line in block.group(1).splitlines():
        if line.startswith('  - '):
            data[key].append(line[4:])
        else:
            key, _, value = line.partition(':')
            data[key] = value.strip().strip('"') or []
    return data


class DefinitionTests(unittest.TestCase):
    def test_agents(self):
        known = {'Agent'} | {'mcp__zimi__' + t['name'] for t in mcp_server.build_tools() + mcp_server.build_tools(session=True)}
        skills = {p.name for p in (ROOT / '.claude/skills').iterdir()}
        files = sorted((ROOT / '.claude/agents').glob('*.md'))
        self.assertEqual(len(files), 15)
        for path in files:
            a = frontmatter(path)
            self.assertEqual(a['name'], path.stem)
            self.assertTrue(a['description'])
            self.assertIn(a['model'], ('haiku', 'sonnet', 'opus', 'inherit'))
            self.assertIn(a['color'], ('red', 'blue', 'green', 'yellow', 'purple', 'orange', 'pink', 'cyan'))
            tools = [t.strip() for t in a['tools'].split(',')]
            self.assertLessEqual(set(tools), known, path.name)
            self.assertEqual('Agent' in tools, a['name'] == 'director')
            self.assertLessEqual(set(a['skills']), skills, path.name)
            self.assertEqual('mcp__zimi__get_render_frames' in tools, a['name'] in
                             {'director', 'editor', 'visual', 'motion', 'captions', 'colorist', 'brand', 'copywriter', 'qa'})
            if a['name'] in ('director', 'qa'):
                self.assertEqual(a['model'], 'opus')

    def test_skills(self):
        folders = sorted((ROOT / '.claude/skills').iterdir())
        self.assertEqual(len(folders), 92)
        for folder in folders:
            s = frontmatter(folder / 'SKILL.md')
            self.assertEqual(s['name'], folder.name)
            self.assertTrue(s['description'])
        p = subprocess.run([sys.executable, 'scripts/gen_style_skills.py', '--check'], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_hooks(self):
        hooks = json.loads((ROOT / '.claude/settings.json').read_text())['hooks']
        for name in telemetry.ACTIONS:
            self.assertIn('studio.telemetry', hooks[name][0]['hooks'][0]['command'])


if __name__ == '__main__':
    unittest.main()
