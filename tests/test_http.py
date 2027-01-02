"""HTTP API tests: the server runs in a thread on an ephemeral port against temporary directories."""
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from studio import engine as e
from studio import server

ROOT = Path(__file__).resolve().parents[1]

# The render worker is a subprocess; point its engine directories at the same temporary tree.
WORKER_SHIM = ('import sys; from pathlib import Path; from studio import engine as e; t=Path(sys.argv[1]); '
               'e.INPUT=t/"input"; e.OUTPUT=t/"output"; e.PROJECTS=t/"projects"; e.LIBRARY=t/"library"; '
               'e.CACHE=e.PROJECTS/".cache"; from studio.worker import main; sys.exit(main(sys.argv[2], resume=len(sys.argv)>3))')


def has(module):
    return (ROOT / 'studio' / f'{module}.py').is_file()


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg missing')
class HttpApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = cls.root = Path(cls.tmp.name)
        for name in ('input', 'output', 'projects', 'library'):
            (t / name).mkdir()
        cls.sample = t / 'sample.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=360x640:rate=30', '-f', 'lavfi', '-i',
                        'sine=frequency=330:sample_rate=48000', '-t', '4', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                        '-c:a', 'aac', str(cls.sample)], check=True)
        cls.patches = [
            patch.multiple(e, INPUT=t / 'input', OUTPUT=t / 'output', PROJECTS=t / 'projects', LIBRARY=t / 'library',
                           CACHE=t / 'projects' / '.cache'),
            patch.object(server, 'worker_command', lambda job, resume=False: [
                sys.executable, '-c', WORKER_SHIM, str(t), job] + (['r'] if resume else [])),
        ]
        for p in cls.patches:
            p.start()
        cls.httpd = server.make_server(0)
        cls.port = cls.httpd.server_port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.upload('sample.mp4', cls.sample.read_bytes())

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        for p in reversed(cls.patches):
            p.stop()
        cls.tmp.cleanup()

    # -- helpers ---------------------------------------------------------------

    @classmethod
    def request(cls, method, path, body=None, headers=None, raw=False):
        conn = http.client.HTTPConnection('127.0.0.1', cls.port, timeout=60)
        headers = dict(headers or {})
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
            headers.setdefault('Content-Type', 'application/json')
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        data = response.read()
        conn.close()
        if not raw and response.getheader('Content-Type', '').startswith('application/json'):
            data = json.loads(data)
        return response.status, data, response

    @classmethod
    def upload(cls, name, data):
        status, body, _ = cls.request('POST', f'/api/upload?name={name}', data)
        assert status == 201, body
        return body

    def project(self):
        status, body, _ = self.request('POST', '/api/projects', {'files': ['sample.mp4'], 'format': '9:16', 'style': 'auto', 'language': 'en'})
        self.assertEqual(status, 201, body)
        return body['job']

    def op(self, job, **op):
        status, body, _ = self.request('POST', f'/api/op/{job}', op)
        self.assertEqual(status, 200, body)
        return body

    # -- security --------------------------------------------------------------

    def test_foreign_host_origin_and_site_are_rejected(self):
        for headers in ({'Host': 'evil.example'}, {'Origin': 'http://evil.example'}, {'Sec-Fetch-Site': 'cross-site'},
                        {'Host': f'evil.example:{self.port}', 'Origin': f'http://evil.example:{self.port}'}):
            status, body, _ = self.request('GET', '/api/capabilities', headers=headers)
            self.assertEqual(status, 403, headers)
            status, _, _ = self.request('POST', '/api/cancel', {'job': 'x'}, headers=headers)
            self.assertEqual(status, 403, headers)

    def test_security_headers_and_static(self):
        status, body, response = self.request('GET', '/', raw=True)
        self.assertEqual(status, 200)
        self.assertIn(b'VIDROK', body)
        self.assertEqual(response.getheader('X-Frame-Options'), 'DENY')
        self.assertEqual(response.getheader('X-Content-Type-Options'), 'nosniff')
        self.assertEqual(response.getheader('Cache-Control'), 'no-store')
        self.assertIn("default-src 'self'", response.getheader('Content-Security-Policy'))
        status, _, response = self.request('GET', '/js/app.js', raw=True)
        self.assertEqual(status, 200)
        self.assertTrue(response.getheader('Content-Type').startswith('text/javascript'))
        for path, mime, magic in (('/assets/vidrok-logo.png', 'image/png', b'\x89PNG'),
                                  ('/assets/vidrok-mark.png', 'image/png', b'\x89PNG'),
                                  ('/favicon.ico', 'image/', b'\x00\x00\x01\x00')):
            status, body, response = self.request('GET', path, raw=True)
            self.assertEqual(status, 200, path)
            self.assertTrue(response.getheader('Content-Type').startswith(mime))
            self.assertTrue(body.startswith(magic))
        for path in ('/assets/../../studio/server.py', '/assets/secret.png', '/js/../../studio/server.py', '/css/%2e%2e/%2e%2e/CLAUDE.md', '/studio/server.py'):
            self.assertEqual(self.request('GET', path, raw=True)[0], 404, path)

    def test_traversal_names_and_bad_patterns(self):
        for path in ('/api/source/..%2F..%2FCLAUDE.md', '/api/source/%2Fetc%2Fpasswd', '/api/media/..%2Fx/waveform',
                     '/output/..%2FCLAUDE.md', '/output/abc.mp4', '/output/0123456789ab.sh',
                     '/api/jobs/..', '/api/segment/0123456789ab/..%2F..%2Ftimeline.json', '/api/events/nothex'):
            status, body, _ = self.request('GET', path)
            self.assertIn(status, (400, 404), path)
            self.assertNotIn(str(self.root), json.dumps(body) if isinstance(body, dict) else '')
        for name in ('..%2Fevil.mp4', 'evil.sh', '.hidden.mp4'):
            self.assertEqual(self.request('POST', f'/api/upload?name={name}', b'data')[0], 400, name)
        job = self.project()
        self.assertEqual(self.request('GET', f'/api/segment/{job}/..%2Ftimeline.json')[0], 400)
        self.assertEqual(self.request('GET', f'/api/events/{"f" * 12}')[0], 404)
        self.assertFalse((self.root / 'projects' / ('f' * 12)).exists(), 'GET must not create projects')

    def test_upload_rules(self):
        self.assertEqual(self.request('POST', '/api/upload?name=sample.mp4', b'data')[0], 409)
        status, body, _ = self.request('POST', '/api/upload?name=broken.mp4', b'not a video')
        self.assertEqual(status, 400, body)
        self.assertFalse((self.root / 'input' / 'broken.mp4').exists())
        with patch.object(server, 'MAX_OTHER', 10):
            self.assertEqual(self.request('POST', '/api/upload?name=big.wav', b'x' * 100)[0], 413)

    def test_oversized_and_malformed_json(self):
        status, body, _ = self.request('POST', '/api/projects', b'{"a":"' + b'x' * (server.MAX_JSON + 10) + b'"}',
                                       {'Content-Type': 'application/json'})
        self.assertEqual(status, 413, body)
        self.assertEqual(self.request('POST', '/api/projects', b'[1]', {'Content-Type': 'application/json'})[0], 400)
        self.assertEqual(self.request('POST', '/api/projects', b'{', {'Content-Type': 'application/json'})[0], 400)
        self.assertEqual(self.request('POST', '/api/projects', b'{}', {'Content-Type': 'text/plain'})[0], 415)

    def test_error_messages_hide_paths(self):
        self.assertNotIn('/home', server.safe_error('failed /home/someone/secret/file.mp4 here'))
        self.assertNotIn(str(e.ROOT), server.safe_error(f'bad {e.ROOT}/studio/x.py'))
        self.assertLessEqual(len(server.safe_error('x' * 900)), 250)

    def test_claude_needs_consent(self):
        status, body, _ = self.request('POST', '/api/assemble', {'mode': 'claude', 'files': ['sample.mp4']})
        self.assertEqual(status, 400)
        self.assertIn('consent', body['error'])
        with self.assertRaisesRegex(Exception, 'consent'):
            server.validate_request({'mode': 'claude', 'files': ['sample.mp4']})

    def test_non_loopback_bind_refused(self):
        with patch.dict(os.environ, {'ZIMI_ALLOW_LAN': '', 'ZIMI_CONTAINER': ''}):
            with self.assertRaises(ValueError):
                server.resolve_host('0.0.0.0')
            self.assertEqual(server.resolve_host(None), '127.0.0.1')

    # -- media and capabilities --------------------------------------------------

    def test_capabilities_and_media(self):
        status, caps, _ = self.request('GET', '/api/capabilities')
        self.assertEqual(status, 200)
        for key in ('claude', 'whisper', 'encoders', 'presets', 'formats', 'ops'):
            self.assertIn(key, caps)
        self.assertIn('split_clip', caps['ops'])
        self.assertEqual(self.request('GET', '/api/health')[1]['ok'], True)
        self.assertEqual(len(self.request('GET', '/api/styles')[1]), 58)
        media = self.request('GET', '/api/media')[1]
        item = next(m for m in media if m['name'] == 'sample.mp4')
        self.assertEqual((item['kind'], item['audio']), ('video', True))
        wave = self.request('GET', '/api/media/sample.mp4/waveform')[1]
        self.assertEqual(wave['rate'], 4)
        self.assertGreater(len(wave['peaks']), 10)
        self.assertGreater(max(wave['peaks']), 0.05)
        status, jpg, _ = self.request('GET', '/api/media/sample.mp4/thumbs?n=4', raw=True)
        self.assertEqual((status, jpg[:2]), (200, b'\xff\xd8'))
        status, part, response = self.request('GET', '/api/source/sample.mp4', headers={'Range': 'bytes=0-99'}, raw=True)
        self.assertEqual((status, len(part)), (206, 100))
        self.assertTrue(response.getheader('Content-Range').startswith('bytes 0-99/'))

    @unittest.skipUnless(has('analysis'), 'studio.analysis not present')
    def test_analysis(self):
        status, data, _ = self.request('GET', '/api/media/sample.mp4/analysis')
        self.assertEqual(status, 200, data)
        self.assertIn('silences', data)
        self.assertTrue(next(m for m in self.request('GET', '/api/media')[1] if m['name'] == 'sample.mp4')['analyzed'])

    # -- editing and events ------------------------------------------------------

    def test_ops_reflected_in_timeline(self):
        job = self.project()
        tl = self.request('GET', f'/api/timeline/{job}')[1]
        self.assertEqual(len(tl['tracks']['video']), 1)
        first = tl['tracks']['video'][0]['id']
        self.op(job, op='add_clip', file='sample.mp4', **{'in': 0, 'out': 1})
        self.op(job, op='trim_clip', id=first, **{'in': 0.5, 'out': 3})
        result = self.op(job, op='split_clip', id=first, at=1.0)
        self.assertEqual(result['event']['origin'], 'user')
        clips = self.request('GET', f'/api/timeline/{job}')[1]['tracks']['video']
        self.assertEqual(len(clips), 3)
        self.assertEqual((clips[0]['in'], clips[0]['out'], clips[1]['out']), (0.5, 1.5, 3))
        self.assertEqual(len(self.op(job, op='undo')['timeline']['tracks']['video']), 2)
        self.assertEqual(len(self.op(job, op='redo')['timeline']['tracks']['video']), 3)
        self.op(job, op='add_text', text='Hello', start=0, duration=1, _origin='claude')
        text = self.request('GET', f'/api/timeline/{job}')[1]['tracks']['text'][0]
        self.assertEqual(text['origin'], 'user', 'clients cannot forge an item origin')
        for bad in ({'op': 'nope'}, {'op': 'trim_clip'}, {'op': 'split_clip', 'id': first, 'at': 99}, {}):
            status, body, _ = self.request('POST', f'/api/op/{job}', bad)
            self.assertEqual(status, 400, body)

    def test_ops_blocked_while_agents_edit(self):
        job = self.project()

        class Busy:
            def poll(self):
                return None
        with patch.multiple(server, PROC=Busy(), ACTIVE=job, ACTIVE_MODE='claude'):
            status, body, _ = self.request('POST', f'/api/op/{job}', {'op': 'undo'})
        self.assertEqual(status, 409, body)

    def test_sse_ids_and_resume(self):
        job = self.project()
        self.op(job, op='set_meta', hook='One')
        e.event(job, 'renderer', 'complete', message='test marker')

        def stream(headers=None, query=''):
            status, data, response = self.request('GET', f'/api/stream/{job}{query}', headers=headers, raw=True)
            self.assertEqual(status, 200)
            self.assertTrue(response.getheader('Content-Type').startswith('text/event-stream'))
            rows, last = [], None
            for block in data.decode().split('\n\n'):
                fields = dict(line.split(': ', 1) for line in block.splitlines() if ': ' in line and not line.startswith(':'))
                if 'data' in fields and fields.get('event') != 'end':
                    rows.append((int(fields['id']), json.loads(fields['data'])))
                last = fields.get('event', last)
            return rows, last

        rows, last = stream()   # closes by itself after the terminal event
        self.assertEqual(last, 'end')
        self.assertEqual([i for i, _ in rows], list(range(1, len(rows) + 1)))
        self.assertEqual(rows[-1][1]['action'], 'complete')
        resumed, _ = stream(headers={'Last-Event-ID': str(rows[1][0])})
        self.assertEqual([i for i, _ in resumed], [i for i, _ in rows[2:]])
        by_query, _ = stream(query=f'?offset={rows[-2][0]}')
        self.assertEqual(len(by_query), 1)
        polled = self.request('GET', f'/api/events/{job}?offset=1')[1]
        self.assertEqual((len(polled['events']), polled['offset']), (len(rows) - 1, len(rows)))

    # -- jobs ----------------------------------------------------------------

    @unittest.skipUnless(has('render') and has('jobs'), 'render workstream not present')
    def test_render_job_produces_output(self):
        job = self.project()
        first = self.request('GET', f'/api/timeline/{job}')[1]['tracks']['video'][0]['id']
        self.op(job, op='trim_clip', id=first, **{'in': 0, 'out': 1.5})
        status, body, _ = self.request('POST', f'/api/render/{job}', {'quality': 'preview', 'encoder': 'cpu'})
        self.assertEqual(status, 202, body)
        deadline = time.time() + 240
        while time.time() < deadline:
            detail = self.request('GET', f'/api/jobs/{job}')[1]
            if not detail['running']:
                break
            time.sleep(0.4)
        log = (self.root / 'projects' / job / 'worker.log').read_text()
        self.assertIn(f'{job}.preview.mp4', detail['outputs'], log[-2000:])
        status, head, _ = self.request('GET', f'/output/{job}.preview.mp4', headers={'Range': 'bytes=0-31'}, raw=True)
        self.assertEqual(status, 206)
        actions = [x['action'] for x in self.request('GET', f'/api/events/{job}')[1]['events']]
        self.assertIn('segment.rendered', actions)
        self.assertIn('job.complete', actions)
        if detail['segments']:
            self.assertEqual(self.request('GET', f'/api/segment/{job}/{detail["segments"][0]}', raw=True)[0], 200)
        status, jpg, _ = self.request('GET', f'/api/frame/{job}?t=0.5', raw=True)
        self.assertEqual((status, jpg[:2]), (200, b'\xff\xd8'))
        listing = self.request('GET', '/api/jobs')[1]
        self.assertTrue(any(j['job'] == job for j in listing['jobs']))

    @unittest.skipUnless(has('render') and has('jobs'), 'render workstream not present')
    def test_assemble_can_be_cancelled(self):
        status, body, _ = self.request('POST', '/api/assemble', {'mode': 'auto', 'files': ['sample.mp4'], 'duration': 3, 'transcribe': False})
        self.assertEqual(status, 202, body)
        job = body['job']
        self.assertEqual(self.request('POST', '/api/assemble', {'mode': 'auto', 'files': ['sample.mp4']})[0], 409)
        time.sleep(0.15)
        self.assertEqual(self.request('POST', '/api/cancel', {'job': job})[0], 200)
        deadline = time.time() + 60
        while (detail := self.request('GET', f'/api/jobs/{job}')[1])['running']:
            self.assertLess(time.time(), deadline)
            time.sleep(0.2)
        actions = [x['action'] for x in self.request('GET', f'/api/events/{job}')[1]['events']]
        self.assertTrue({'job.cancelled'} & set(actions), actions)
        self.assertNotIn('job.complete', actions)
        self.assertTrue(detail['resumable'])

    @unittest.skipUnless(has('brand') and has('trends'), 'library workstream not present')
    def test_library_endpoints(self):
        status, brand, _ = self.request('POST', '/api/brands', {'name': 'Test Kit', 'colors': {
            'primary': '#112233', 'secondary': '#445566', 'text': '#ffffff', 'background': '#000000'}})
        self.assertEqual(status, 201, brand)
        png = self.root / 'logo.png'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:size=32x32', '-frames:v', '1', str(png)], check=True)
        status, body, _ = self.request('POST', f'/api/brands/{brand["id"]}/logo', png.read_bytes())
        self.assertEqual(status, 200, body)
        self.assertEqual(self.request('POST', f'/api/brands/{brand["id"]}/font?name=..%2Fx.ttf', b'x' * 40)[0], 400)
        self.assertEqual(self.request('GET', '/api/brands')[1][0]['id'], brand['id'])
        job = self.project()
        self.op(job, op='add_text', text='Title card', start=0, duration=1)
        status, template, _ = self.request('POST', '/api/templates', {'job': job, 'name': 'My look'})
        self.assertEqual(status, 201, template)
        other = self.project()
        status, applied, _ = self.request('POST', f'/api/templates/{template["id"]}/apply', {'job': other, 'values': {}})
        self.assertEqual(status, 200, applied)
        self.assertEqual(applied['timeline']['tracks']['text'][0]['text'], 'Title card')
        status, report, _ = self.request('POST', '/api/trends', {'niche': 'coffee', 'country': 'UZ', 'language': 'uz', 'audience': 'students'})
        self.assertEqual(status, 201, report)
        status, body, _ = self.request('POST', f'/api/trends/{report["id"]}/evidence', {'pattern': 'x', 'source_type': 'web-research'})
        self.assertEqual(status, 400, body)
        status, body, _ = self.request('POST', f'/api/trends/{report["id"]}/evidence', {
            'url': 'https://example.org/a', 'observed_on': time.strftime('%Y-%m-%d'), 'pattern': 'Show result first',
            'source_type': 'operator-observation'})
        self.assertEqual(status, 201, body)
        self.assertEqual(len(self.request('GET', f'/api/trends/{report["id"]}')[1]['evidence']), 1)
        self.assertEqual(self.request('GET', f'/api/trends/{report["id"]}/markdown', raw=True)[0], 200)

    def test_missing_feature_is_503(self):
        with self.assertRaises(server.ApiError) as ctx:
            server.lazy('does_not_exist', 'x', 'Thing')
        self.assertEqual((ctx.exception.status, str(ctx.exception)), (503, 'Thing not available yet'))


if __name__ == '__main__':
    unittest.main()
