"""1.0: concurrent edits, render queue, sentence-internal fillers, supplied music and images, brand assets."""
import json
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from studio import analysis, autoedit, claude_bridge, jobs, reframe, render, runner, server, timeline
from studio import engine as e
from tests.test_automation import Base, ffmpeg, sentence, tone_clip
from tests.test_http import HttpApi

ROOT = Path(__file__).resolve().parents[1]
EDITOR = '''
import sys
from pathlib import Path
from studio import engine as e, timeline as T
e.PROJECTS = Path(sys.argv[1])
for i in range(12):
    T.apply_op(sys.argv[2], {'op': 'add_text', 'text': f'{sys.argv[3]}-{i}', 'start': i, 'duration': 1}, {'origin': 'claude', 'agent': 'motion'})
'''


class Concurrency(Base):
    def test_edits_from_several_processes_all_survive(self):
        job = 'c' * 12
        timeline.create(job, timeline.empty(job, '9:16', 'talking-head', 'en'), {'origin': 'user'})
        procs = [subprocess.Popen([sys.executable, '-c', EDITOR, str(e.PROJECTS), job, str(n)], cwd=ROOT, stderr=subprocess.PIPE)
                 for n in range(4)]
        for p in procs:
            _, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err.decode())
        tl = timeline.load(job)
        self.assertEqual({t['text'] for t in tl['tracks']['text']}, {f'{n}-{i}' for n in range(4) for i in range(12)})
        self.assertEqual(tl['version'], 49)
        events = [json.loads(x) for x in (e.job_dir(job) / 'events.jsonl').read_text().splitlines()]
        self.assertEqual([x['version'] for x in events], list(range(1, 50)))
        self.assertEqual(len(list((e.job_dir(job) / 'history').glob('v*.json'))), 48)


class Analysis(Base):
    def test_analysis_decodes_once_and_matches_the_standalone_tracker(self):
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=30:duration=3', '-pix_fmt', 'yuv420p', self.inp / 'a.mp4')
        analysis.analyze('a.mp4')
        with patch.object(reframe.subprocess, 'Popen', side_effect=AssertionError('decoded again')):
            shared = reframe.track('a.mp4')
        (e.CACHE / f'{analysis.media_key("a.mp4")}.subject.json').unlink()
        alone = reframe.track('a.mp4')
        self.assertEqual(shared['columns'], alone['columns'])


class Editing(Base):
    def setUp(self):
        super().setUp()
        tone_clip(self.inp / 'talk.mp4', 20, [(1, 6), (8, 13)], size='640x360')

    def test_hesitations_inside_a_sentence_are_cut_from_picture_and_captions(self):
        said = [sentence(1.0, 'We tested um the new camera for uh three days.'), sentence(8.0, "Bu ya'ni juda yaxshi natija berdi.")]
        autoedit.assemble('a' * 12, ['talk.mp4'], target=12, style='talking-head', transcripts={'talk.mp4': {'language': 'en', 'segments': said}})
        tl = timeline.load('a' * 12)
        for w in (said[0]['words'][2], said[0]['words'][7]):
            middle = (w['start'] + w['end']) / 2
            self.assertFalse(any(c['in'] < middle < c['out'] for c in tl['tracks']['video']), w)
        spoken = ' '.join(c['text'] for c in tl['tracks']['captions'])
        self.assertNotRegex(spoken, r'\b(um|uh)\b')
        self.assertIn('three days', spoken)
        self.assertIn("ya'ni", spoken)              # a real word, not only a filler: kept inside a sentence

    def test_opening_question_is_answered_and_replies_do_not_open(self):
        tone_clip(self.inp / 'ask.mp4', 40, [(1, 38)], size='320x240')
        said = {'language': 'en', 'segments': [
            sentence(1.0, 'Yeah, why did 3 cameras fail?'), sentence(6.0, 'How do you film in 10 degrees below zero?'),
            sentence(12.0, 'We keep every battery inside our jackets.'), sentence(20.0, 'Never always best secret truth 5 mistake one two three.'),
            sentence(28.0, 'Another strong 7 number sentence with the best secret truth.')]}
        report = autoedit.assemble('e' * 12, ['ask.mp4'], target=7, transcripts={'ask.mp4': said})
        text = {u['id']: u['text'] for u in report['units']}
        self.assertEqual([text[i] for i in report['timeline']['order']][:2],
                         ['How do you film in 10 degrees below zero?', 'We keep every battery inside our jackets.'])

    def test_music_and_image_are_used_with_footage(self):
        ffmpeg('-f', 'lavfi', '-i', 'sine=frequency=220:duration=4', self.inp / 'song.mp3')
        ffmpeg('-f', 'lavfi', '-i', 'color=red:s=200x100', '-frames:v', '1', self.inp / 'logo.png')
        said = {'language': 'en', 'segments': [sentence(1.0, 'This is one complete sentence for the test video.'),
                                             sentence(8.0, 'Here is another complete sentence for the test.')]}
        report = autoedit.assemble('b' * 12, ['song.mp3', 'talk.mp4', 'logo.png'], target=8, transcripts={'talk.mp4': said})
        tl = timeline.load('b' * 12)
        total = timeline.duration(tl)
        music = tl['tracks']['audio']
        self.assertGreater(len(music), 1)           # a 4 s track repeats under a longer cut
        self.assertAlmostEqual(music[-1]['start'] + music[-1]['out'] - music[-1]['in'], total, delta=0.6)
        self.assertEqual([o['file'] for o in tl['tracks']['overlay']], ['logo.png'])
        self.assertLessEqual(tl['tracks']['overlay'][0]['start'] + 3, total + 0.01)
        self.assertEqual({x['use'] for x in report['supplied']}, {'music', 'image'})
        with self.assertRaisesRegex(ValueError, 'at least one video'):
            autoedit.assemble('d' * 12, ['song.mp3'])

    def test_noisy_speech_is_denoised_and_clean_speech_is_not(self):
        words = [{'start': 1.0, 'end': 5.9}]
        level = lambda pause: {'energy': [pause] * 2 + [-20.0] * 10 + [pause] * 8}
        self.assertLess(autoedit.speech_noise(level(-38.0), words), autoedit.NOISY_SNR)
        self.assertGreater(autoedit.speech_noise(level(-65.0), words), autoedit.NOISY_SNR)
        self.assertIsNone(autoedit.speech_noise(level(-65.0), []))


class FrameMath(Base):
    def test_many_transitions_do_not_accumulate_rounding(self):
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=30:duration=60', '-pix_fmt', 'yuv420p', self.inp / 'a.mp4')
        for overlap in (0.15, 0.117, 0.217, 0.283):          # 4.5, 3.51, 6.51 and 8.49 frames
            job = timeline.new_id('x')[2:] * 2
            timeline.create(job, timeline.empty(job, '9:16', 'talking-head', 'en'), {'origin': 'user'})
            for i in range(24):
                tl, ev = timeline.apply_op(job, {'op': 'add_clip', 'file': 'a.mp4', 'in': i, 'out': i + 1.211})
                if i:
                    tl, _ = timeline.apply_op(job, {'op': 'set_transition', 'id': ev['target'], 'type': 'fade', 'duration': overlap})
            ctx = render._Ctx(job, tl, 'preview', 'cpu', None)
            self.assertAlmostEqual(ctx.total, timeline.duration(tl), delta=0.034)
            for got, (start, _) in zip(ctx.starts, timeline.video_layout(tl)):
                self.assertAlmostEqual(got / render.FPS, start, delta=0.034)


class ClaudeStatus(unittest.TestCase):
    def check(self, reply):
        with tempfile.TemporaryDirectory() as tmp:
            cli = Path(tmp) / 'claude'
            cli.write_text(f'#!/bin/sh\n[ -z "$ANTHROPIC_API_KEY" ] || exit 9\n{reply}\n')
            cli.chmod(0o755)
            with patch.dict('os.environ', {'PATH': f'{tmp}:/usr/bin:/bin', 'ANTHROPIC_API_KEY': 'x'}), \
                    patch.dict(claude_bridge._STATUS, {'until': 0.0, 'binary': None}):
                return claude_bridge.status()

    def test_installed_is_not_the_same_as_signed_in(self):
        self.assertEqual(self.check("echo '{\"loggedIn\": false}'; exit 1"), 'signed-out')
        self.assertEqual(self.check("echo '{\"loggedIn\": true}'"), 'ready')
        self.assertEqual(self.check('echo unknown command; exit 1'), 'ready')


class Queue(HttpApi):
    """Inherits the live server; only the queue tests below run here."""

    def finish(self, job, limit=120):
        end = time.time() + limit
        while (d := self.request('GET', f'/api/jobs/{job}')[1])['running'] or d['queued']:
            self.assertLess(time.time(), end)
            time.sleep(0.2)
        return d

    def assemble(self):
        status, body, _ = self.request('POST', '/api/assemble', {'mode': 'auto', 'files': ['sample.mp4'], 'duration': 3, 'transcribe': False})
        self.assertEqual(status, 202, body)
        return body

    def test_jobs_wait_run_in_order_and_can_be_removed(self):
        first, second, third = self.assemble(), self.assemble(), self.assemble()
        self.assertEqual([x['queued'] for x in (first, second, third)], [0, 1, 2])
        listing = self.request('GET', '/api/jobs')[1]
        self.assertEqual((listing['active'], listing['queue']), (first['job'], [second['job'], third['job']]))
        self.assertEqual(runner.report(second['job'])['status'], 'queued')
        self.assertEqual(self.request('POST', f'/api/resume/{second["job"]}', {})[0], 409)
        self.assertEqual(self.request('POST', '/api/cancel', {'job': second['job']})[0], 200)
        self.assertEqual(self.finish(first['job'])['state']['status'], 'done')
        self.assertEqual(self.finish(third['job'])['state']['status'], 'done')
        removed = self.request('GET', f'/api/jobs/{second["job"]}')[1]
        self.assertEqual((removed['state']['status'], removed['resumable'], removed['outputs']), ('cancelled', True, []))
        self.assertLess(jobs.state(first['job'])['updated'], jobs.state(third['job'])['stages']['analyze']['time'] + 0.5)

    def test_waits_for_a_worker_started_elsewhere(self):
        with patch.object(server, 'outside_worker', lambda: 'f' * 12):
            body = self.assemble()
            self.assertEqual(body['queued'], 1)
            self.assertFalse(server.worker_running())
        self.assertEqual(self.finish(body['job'])['state']['status'], 'done')      # picked up by the timer

    def test_a_restart_leaves_waiting_jobs_resumable(self):
        job = jobs.create({'mode': 'auto', 'files': ['sample.mp4']})
        jobs.set_status(job, 'queued', pid=None, waiting=True)
        self.assertIn(job, jobs.recover_on_startup())
        self.assertTrue(jobs.resumable(job))

    def test_music_alone_is_refused(self):
        (e.INPUT / 'only.mp3').write_bytes(b'x')
        try:
            status, body, _ = self.request('POST', '/api/assemble', {'mode': 'auto', 'files': ['only.mp3']})
        finally:
            (e.INPUT / 'only.mp3').unlink()
        self.assertEqual(status, 400)
        self.assertIn('at least one video', body['error'])

    def test_brand_assets(self):
        for name in ('/img/mark.svg', '/img/favicon.svg', '/favicon.ico'):
            status, body, headers = self.request('GET', name, raw=True)
            self.assertEqual(status, 200, name)
            self.assertTrue(ET.fromstring(body).tag.endswith('svg'))
        self.assertEqual(self.request('GET', '/img/../server.py', raw=True)[0], 404)
        self.assertEqual(self.request('GET', '/api/health')[1]['name'], 'VIDROK')


for _name in dir(HttpApi):                          # do not repeat the inherited API tests
    if _name.startswith('test_') and _name not in Queue.__dict__:
        setattr(Queue, _name, None)


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for case in (Concurrency, Analysis, Editing, FrameMath, ClaudeStatus, Queue):
        suite.addTests(loader.loadTestsFromTestCase(case))
    return suite


if __name__ == '__main__':
    unittest.main()
