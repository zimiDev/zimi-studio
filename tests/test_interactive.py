"""Standalone (interactive) MCP mode, hook attribution without ZIMI_JOB, and the CLI.

Processes run from a copy of studio/ in a temporary root, so they never touch real projects.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import mcp_server, telemetry

ROOT = Path(__file__).resolve().parents[1]
HAS_FFMPEG = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))
SESSION = '11111111-2222-3333-4444-555555555555'


def rows(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()] if Path(path).exists() else []


def clone():
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    shutil.copytree(ROOT / 'studio', root / 'studio', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(ROOT / 'scripts', root / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy(ROOT / 'zimi', root / 'zimi')
    for name in ('input', 'output', 'projects'):
        (root / name).mkdir()
    return tmp, root


def env():
    return {k: v for k, v in os.environ.items() if not k.startswith('ZIMI_')} | {'ZIMI_PORT': '1'}


class Client:
    """A real stdio session with scripts/zimi-mcp; hook() runs the real hook command first."""

    def __init__(self, root):
        self.root, self.n = root, 0
        self.proc = subprocess.Popen([str(root / 'scripts/zimi-mcp')], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, env=env(), cwd=root)

    def rpc(self, method, params=None):
        self.n += 1
        self.proc.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': self.n, 'method': method, 'params': params or {}}) + '\n')
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())['result']

    def hook(self, **payload):
        p = subprocess.run(['python3', '-m', 'studio.telemetry'], input=json.dumps({'session_id': SESSION, **payload}),
                           text=True, cwd=self.root, env=env(), capture_output=True, timeout=10)
        assert (p.returncode, p.stdout) == (0, ''), p.stderr

    def call(self, name, args=None, agent=None):
        meta = {}
        if agent:
            use = f'toolu_{self.n}'
            self.hook(hook_event_name='PreToolUse', tool_name='mcp__zimi__' + name, tool_use_id=use,
                      agent_id='id-' + agent, agent_type=agent, tool_input=args or {})
            meta = {'claudecode/toolUseId': use}
        r = self.rpc('tools/call', {'name': name, 'arguments': args or {}, '_meta': meta})
        text = r['content'][0]['text']
        return r['isError'], (text if r['isError'] else json.loads(text))

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=20)
        self.proc.stdout.close()


class Base(unittest.TestCase):
    def setUp(self):
        tmp, self.root = clone()
        self.addCleanup(tmp.cleanup)


@unittest.skipUnless(HAS_FFMPEG, 'FFmpeg required')
class StandaloneTest(Base):
    def test_full_session_over_stdio(self):
        c = Client(self.root)
        self.addCleanup(c.close)
        init = c.rpc('initialize', {'protocolVersion': '2025-06-18'})
        self.assertIn('instructions', init)
        names = [t['name'] for t in c.rpc('tools/list')['tools']]
        self.assertLessEqual(set(mcp_server.SESSION_TOOLS), set(names))
        self.assertNotIn('request_preview_render', names)
        for name, args in (('get_project', {}), ('render', {'quality': 'preview'}), ('job_status', {}),
                           ('add_text', {'text': 'x', 'start': 0})):
            err, message = c.call(name, args)
            self.assertTrue(err, name)
            self.assertIn('No project is open', message)
        self.assertEqual(c.call('list_media'), (False, []))
        self.assertTrue(c.call('open_project', {'job': '../../etc'})[0])
        self.assertTrue(c.call('generate_motion_scenes', {'lines': ['a'], 'beat': 9})[0])
        self.assertEqual(c.call('list_projects'), (False, []))

        # A subagent starts before any project exists: the event is kept and delivered at binding.
        c.hook(hook_event_name='SubagentStart', agent_id='id-motion', agent_type='motion')
        err, project = c.call('create_project', {'format': '1:1', 'language': 'uz'}, agent='director')
        self.assertFalse(err, project)
        job = project['job']
        err, built = c.call('generate_motion_scenes', {'lines': ['Salom', '2027 yil'], 'beat': 1.2, 'format': '1:1'},
                            agent='motion')
        self.assertFalse(err, built)
        self.assertEqual(built['job'], job)
        c.hook(hook_event_name='SubagentStop', agent_id='id-motion', agent_type='motion')
        err, queued = c.call('render', {'quality': 'preview'}, agent='director')
        self.assertFalse(err, queued)
        err, busy = c.call('render', {'quality': 'preview'})
        self.assertTrue(err)
        self.assertIn('Another render is running', busy)
        for _ in range(8):
            err, status = c.call('job_status', {'wait': 30})
            if status['status'] not in ('queued', 'running'):
                break
        self.assertEqual(status['status'], 'done', status)
        self.assertTrue(status['qa']['pass'], status)
        err, out = c.call('get_outputs')
        self.assertIn(f'output/{job}.preview.mp4', [f['path'] for f in out['files']])
        self.assertTrue(out['qa']['pass'])
        self.assertTrue((self.root / 'output' / f'{job}.preview.mp4').is_file())
        err, url = c.call('studio_url')
        self.assertEqual((url['url'], url['reachable']), (f'http://127.0.0.1:1/?view=studio#{job}', False))

        events = rows(self.root / 'projects' / job / 'events.jsonl')
        edits = [r for r in events if r['action'] in ('timeline.created', 'timeline.op')]
        self.assertEqual({r['origin'] for r in edits}, {'claude'})
        self.assertEqual({r['attribution'] for r in edits}, {'meta'})
        self.assertEqual({r['agent'] for r in edits if r['action'] == 'timeline.op'}, {'motion'})
        hooked = [(r['action'], r['agent']) for r in events if r['origin'] == 'claude' and r['action'] in
                  ('agent.started', 'agent.finished', 'tool.started')]
        self.assertIn(('agent.started', 'motion'), hooked)
        self.assertIn(('agent.finished', 'motion'), hooked)
        self.assertIn(('tool.started', 'director'), hooked)
        c.hook(hook_event_name='SessionEnd')
        self.assertEqual(sorted(p.name for p in (self.root / 'projects/.sessions').glob(SESSION + '*')), [])

        # A later server can reopen the project.
        c2 = Client(self.root)
        self.addCleanup(c2.close)
        self.assertEqual(c2.call('open_project', {'job': job})[1]['job'], job)

    def test_tracked_reframe_and_sound_design(self):
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=30', '-t', '3',
                        '-pix_fmt', 'yuv420p', str(self.root / 'input/wide.mp4')], check=True)
        c = Client(self.root)
        self.addCleanup(c.close)
        schemas = {t['name']: t['inputSchema']['properties'] for t in c.rpc('tools/list')['tools']}
        self.assertIn('track', schemas['set_reframe'])
        self.assertIn('sound', schemas['set_project'])
        self.assertFalse(c.call('create_project', {'format': '9:16'})[0])
        err, added = c.call('add_clip', {'file': 'wide.mp4', 'in': 0, 'out': 2})
        self.assertFalse(err, added)
        err, framed = c.call('set_reframe', {'id': added['target'], 'track': True})
        self.assertFalse(err, framed)
        self.assertIn(framed['applied']['fit'], ('fill', 'fit'))
        self.assertNotIn('track', framed['applied'])
        err, sounded = c.call('set_project', {'sound': {'bpm': 100, 'whoosh': [added['target']]}})
        self.assertFalse(err, sounded)
        design = c.call('get_timeline')[1]['audio_master']['design']
        self.assertEqual((design['bpm'], design['whoosh']), (100, [added['target']]))
        self.assertFalse(c.call('set_project', {'sound': None})[0])
        self.assertIsNone(c.call('get_timeline')[1]['audio_master'].get('design'))
        self.assertTrue(c.call('set_project', {'sound': {'bpm': 10}})[0])

    def test_motion_creates_a_project_and_consent_is_explicit(self):
        c = Client(self.root)
        self.addCleanup(c.close)
        err, built = c.call('generate_motion_scenes', {'lines': ['Salom'], 'beat': 1.2, 'format': '1:1'})
        self.assertFalse(err, built)
        self.assertFalse(c.call('get_project')[1]['transcript_allowed'])
        self.assertTrue(c.call('set_captions', {'items': []})[0])
        err, opened = c.call('open_project', {'job': built['job'], 'transcript_consent': True})
        self.assertTrue(opened['transcript_allowed'])
        self.assertIn('transcript.consent', [r['action'] for r in rows(self.root / 'projects' / built['job'] / 'events.jsonl')])


class TelemetryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.proj = Path(tmp.name) / 'projects'
        self.job = 'abcdef012345'
        (self.proj / self.job).mkdir(parents=True)

    def hook(self, **payload):
        clean = {k: v for k, v in os.environ.items() if k != 'ZIMI_EVENT_FILE'}
        with patch.dict(os.environ, clean, clear=True), patch.object(telemetry, 'PROJECTS', self.proj), \
                patch.object(sys, 'stdin', io.StringIO(json.dumps(payload))):
            telemetry.main()

    def test_pending_bind_and_session_isolation(self):
        events = self.proj / self.job / 'events.jsonl'
        self.hook(hook_event_name='SubagentStart', session_id='aaa', agent_type='editor', agent_id='e1', prompt='SECRET')
        self.assertFalse(events.exists())
        telemetry.bind('aaa', self.job, self.proj)
        self.assertEqual([(r['action'], r['agent']) for r in rows(events)], [('agent.started', 'editor')])
        self.hook(hook_event_name='Stop', session_id='aaa')
        self.hook(hook_event_name='Stop', session_id='bbb')  # another session: not bound, must not leak in
        self.assertEqual(len(rows(events)), 2)
        self.assertNotIn('SECRET', events.read_text())
        self.hook(hook_event_name='Stop', session_id='../../x')
        self.assertFalse((self.proj.parent / 'x.pending.jsonl').exists())
        telemetry.bind('aaa', '../etc', self.proj)
        telemetry.bind('aaa', '000000000000', self.proj)  # no such job: nothing created
        self.assertFalse((self.proj / '000000000000').exists())

    def test_fallback_does_not_borrow_from_another_session(self):
        srv = mcp_server.Server(None, {})
        with patch.object(mcp_server.e, 'PROJECTS', self.proj):
            srv.session = 'aaa'
            self.hook(hook_event_name='PreToolUse', session_id='bbb', tool_name='mcp__zimi__list_media', agent_type='editor')
            self.assertEqual(srv.attribute('list_media', None)[1], 'unverified')
            self.hook(hook_event_name='PreToolUse', session_id='aaa', tool_name='mcp__zimi__list_media', agent_type='motion')
            actor, how = srv.attribute('list_media', None)
            self.assertEqual((actor['agent'], how), ('motion', 'hook'))

    def test_repository_registration(self):
        config = json.loads((ROOT / '.mcp.json').read_text())['mcpServers']['zimi']
        self.assertTrue(config['command'].endswith('scripts/zimi-mcp'))
        self.assertTrue(os.access(ROOT / 'scripts/zimi-mcp', os.X_OK) and os.access(ROOT / 'zimi', os.X_OK))


@unittest.skipUnless(HAS_FFMPEG, 'FFmpeg required')
class CliTest(Base):
    def zimi(self, *args, code=0):
        p = subprocess.run([str(self.root / 'zimi'), *args], capture_output=True, text=True, env=env(), timeout=240)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def test_motion_end_to_end(self):
        out = self.zimi('motion', '--line', 'Salom', '--line', '2027 yil', '--beat', '1.2', '--format', '1:1')
        job = out.split()[1]
        self.assertIn(f'Output: output/{job}.preview.mp4', out)
        self.assertIn('QA: PASS', out)
        self.assertTrue((self.root / 'output' / f'{job}.preview.mp4').is_file())
        self.assertEqual(json.loads(self.zimi('status', job))['status'], 'done')
        self.assertIn(job, self.zimi('projects'))
        self.assertIn('QA: PASS', self.zimi('render', job))
        self.assertIn('motion-' + job, self.zimi('media'))

    def test_bad_arguments(self):
        self.zimi('render', 'nope', code=2)
        self.zimi('motion', '--line', 'a', '--beat', '9', code=2)
        self.zimi('assemble', '../x.mp4', code=2)
        self.assertIn('talking-head', self.zimi('styles'))


if __name__ == '__main__':
    unittest.main()
