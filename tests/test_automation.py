"""Analysis, assembly, social copy, jobs and worker tests on synthetic media (flite for speech)."""
import importlib.util
import json
import os
import signal
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import analysis, autoedit, jobs, social, timeline, worker
from studio import engine as e

HAS_FFMPEG = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))


def ffmpeg(*args):
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *map(str, args)], check=True)


def tone_clip(path, seconds, on, size='320x240'):
    """testsrc2 picture with a 440 Hz tone audible only inside the ``on`` ranges."""
    gate = '+'.join(f'between(t,{a},{b})' for a, b in on) or '0'
    ffmpeg('-f', 'lavfi', '-i', f'testsrc2=size={size}:rate=30:duration={seconds}',
           '-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate=48000:duration={seconds}',
           '-af', f"volume='{gate}':eval=frame", '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
           '-c:a', 'aac', '-shortest', path)


def sentence(start, text, word=0.3, gap=0.05, pauses=None):
    """Fake transcript segment with evenly spaced words; ``pauses`` adds silence before word index."""
    words, t = [], start
    for i, w in enumerate(text.split()):
        t += (pauses or {}).get(i, 0)
        words.append({'start': round(t, 3), 'end': round(t + word, 3), 'word': w, 'prob': 1.0})
        t += word + gap
    return {'start': start, 'end': words[-1]['end'], 'text': text, 'words': words}


SEGMENTS = [
    sentence(1.0, 'So we started the project in a small room.'),
    sentence(6.0, 'Um.'),
    sentence(8.0, 'The camera setup took a while but it was worth it.', pauses={6: 0.8}),
    sentence(16.0, 'Why do most videos fail in 3 seconds?'),
    sentence(22.0, 'Thanks for watching our small studio today.'),
]
TRANSCRIPT = {'language': 'en', 'segments': SEGMENTS, 'model': 'fake'}
ALL_WORDS = [w for s in SEGMENTS for w in s['words']]


@unittest.skipUnless(HAS_FFMPEG, 'FFmpeg required')
class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.inp, self.out, self.proj = root / 'input', root / 'output', root / 'projects'
        for p in (self.inp, self.out, self.proj):
            p.mkdir()
        patcher = patch.multiple(e, INPUT=self.inp, OUTPUT=self.out, PROJECTS=self.proj, CACHE=self.proj / '.cache')
        patcher.start()
        self.addCleanup(patcher.stop)

    def events(self, job):
        return [json.loads(x) for x in (self.proj / job / 'events.jsonl').read_text().splitlines()]


class AnalysisTest(Base):
    def test_silences_and_scenes_at_known_times(self):
        ffmpeg('-f', 'lavfi', '-i', 'color=c=black:s=320x240:r=30:d=0.1',
               '-f', 'lavfi', '-i', 'color=c=red:s=320x240:r=30:d=3',
               '-f', 'lavfi', '-i', 'color=c=blue:s=320x240:r=30:d=3',
               '-f', 'lavfi', '-i', 'color=c=white:s=320x240:r=30:d=3',
               '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=9',
               '-filter_complex', "[1:v][2:v][3:v]concat=n=3:v=1:a=0[v];"
               "[4:a]volume='between(t,0,2)+between(t,3,5)+between(t,6,9)':eval=frame[a]",
               '-map', '[v]', '-map', '[a]', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', self.inp / 'a.mp4')
        seen = []
        data = analysis.analyze('a.mp4', progress=lambda f, label: seen.append(f))
        self.assertEqual(len(data['silences']), 2, data['silences'])
        for got, want in zip(data['silences'], [(2, 3), (5, 6)]):
            self.assertAlmostEqual(got[0], want[0], delta=0.15)
            self.assertAlmostEqual(got[1], want[1], delta=0.15)
        self.assertEqual(len(data['scenes']), 2, data['scenes'])
        self.assertAlmostEqual(data['scenes'][0], 3, delta=0.15)
        self.assertAlmostEqual(data['scenes'][1], 6, delta=0.15)
        self.assertTrue(data['audio'])
        self.assertEqual((data['width'], data['height'], data['fps']), (320, 240, 30))
        self.assertIsNotNone(data['loudness']['I'])
        self.assertAlmostEqual(len(data['energy']), 18, delta=1)
        self.assertLess(data['energy'][5], data['energy'][1] - 30)
        self.assertEqual(seen[-1], 1.0)
        self.assertEqual(analysis.cached('a.mp4'), data)

    def test_motion_and_saliency_focus(self):
        ffmpeg('-f', 'lavfi', '-i', 'color=c=black:s=640x360:r=30:d=4', '-f', 'lavfi', '-i', 'color=c=white:s=60x60:r=30:d=4',
               '-filter_complex', "[0][1]overlay=x='80+40*sin(t*3)':y=150", '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
               self.inp / 'box.mp4')
        data = analysis.analyze('box.mp4')
        self.assertFalse(data['audio'])
        self.assertEqual(data['silences'], [])
        self.assertGreater(max(data['motion']), 0.002)
        self.assertLess(data['focus'][0]['x'], 0.45)
        self.assertEqual(data['focus'][0]['method'], 'saliency')


class AssembleTest(Base):
    def setUp(self):
        super().setUp()
        tone_clip(self.inp / 'talk.mp4', 30, [(s['start'], s['end']) for s in SEGMENTS])

    def assemble(self, job='aaaaaaaaaaaa', **kw):
        kw.setdefault('transcripts', {'talk.mp4': TRANSCRIPT})
        kw.setdefault('target', 14)
        kw.setdefault('style', 'talking-head')
        report = autoedit.assemble(job, ['talk.mp4'], **kw)
        return report, timeline.load(job)

    def test_cuts_hook_order_captions(self):
        report, tl = self.assemble()
        clips = tl['tracks']['video']
        # never inside a word
        for c in clips:
            for edge in (c['in'], c['out']):
                for w in ALL_WORDS:
                    self.assertFalse(w['start'] + 0.001 < edge < w['end'] - 0.001, (edge, w))
        # the 0.85 s pause inside the camera sentence is removed
        pause = (SEGMENTS[2]['words'][5]['end'], SEGMENTS[2]['words'][6]['start'])
        self.assertGreater(pause[1] - pause[0], 0.35)
        mid = sum(pause) / 2
        self.assertFalse(any(c['in'] <= mid <= c['out'] for c in clips))
        # filler-only unit rejected
        um = next(u for u in report['units'] if u['text'] == 'Um.')
        self.assertEqual((um['status'], um['reject_reason']), ('rejected', 'filler words only'))
        # hook first, then chronological
        units = {u['id']: u for u in report['units']}
        order = [units[i] for i in report['timeline']['order']]
        self.assertTrue(order[0]['text'].startswith('Why do most'))
        self.assertEqual(order[0]['role'], 'hook')
        self.assertEqual([u['start'] for u in order[1:]], sorted(u['start'] for u in order[1:]))
        self.assertAlmostEqual(clips[0]['in'], 16.0 - 0.08, places=3)
        # duration within tolerance
        self.assertLessEqual(timeline.duration(tl), 15.0)
        self.assertGreaterEqual(timeline.duration(tl), 14 * 0.75)
        # captions in NEW timeline time: first spoken word of the hook is exactly PAD after 0
        caps = tl['tracks']['captions']
        self.assertEqual(caps[0]['words'][0]['word'], 'Why')
        self.assertAlmostEqual(caps[0]['words'][0]['start'], 0.08, places=3)
        for c in caps:
            self.assertLessEqual(len(c['text']), 32)
            self.assertLessEqual(len(c['words']), 7)
        for a, b in zip(caps, caps[1:]):
            self.assertGreaterEqual(b['start'], a['end'])
        # an arbitrary later word, computed independently from clip lengths
        later = clips[1]
        first = next(w for w in ALL_WORDS if w['start'] >= later['in'] - 0.001)
        expected = (clips[0]['out'] - clips[0]['in']) + (first['start'] - later['in'])
        got = next(w for c in caps for w in c['words'] if w['start'] >= timeline.video_layout(tl)[1][0] - 0.001)
        self.assertEqual(got['word'], first['word'])
        self.assertAlmostEqual(got['start'], expected, delta=0.002)
        self.assertEqual(tl['meta']['hook'], 'Why do most videos fail in 3 seconds?')
        self.assertEqual(tl['language'], 'en')
        self.assertTrue(all(c['speed'] == 1.0 and not c['ramp'] for c in clips))
        saved = json.loads((self.proj / 'aaaaaaaaaaaa/decisions.json').read_text())
        self.assertEqual(saved['schema'], 'zimi.decisions/1')
        self.assertTrue(saved['limitations'])
        self.assertTrue(all(u['status'] in ('chosen', 'rejected') for u in saved['units']))
        ops = [r for r in self.events('aaaaaaaaaaaa') if r['action'].startswith('timeline.')]
        self.assertEqual({r['origin'] for r in ops}, {'stage'})
        self.assertTrue({'director', 'editor', 'captions', 'audio', 'visual', 'scriptwriter'} <= {r['agent'] for r in ops})
        added = [r['target'] for r in ops if r['op']['op'] == 'add_clip']
        self.assertEqual(added, [c['id'] for c in clips])

    def test_captions_account_for_transition_overlap(self):
        report, tl = self.assemble(style='saas-demo')
        clips, layout = tl['tracks']['video'], timeline.video_layout(tl)
        crossed = [i for i, c in enumerate(clips) if i and c['transition']['type'] != 'cut']
        self.assertTrue(crossed)
        for i in crossed:
            d = clips[i]['transition']['duration']
            self.assertLessEqual(d, 0.15)       # never longer than the padding, so no word is faded
            self.assertAlmostEqual(layout[i][0], layout[i - 1][1] - d, delta=0.002)
        i = crossed[0]
        word = next(w for w in ALL_WORDS if w['start'] >= clips[i]['in'] - 0.001)
        lengths = [c['out'] - c['in'] for c in clips[:i]]
        start = sum(lengths) - sum(c['transition']['duration'] for c in clips[1:i + 1])
        got = [w for c in tl['tracks']['captions'] for w in c['words'] if w['word'] == word['word']]
        self.assertTrue(any(abs(g['start'] - (start + word['start'] - clips[i]['in'])) < 0.003 for g in got), got)

    def test_no_transcript_is_reported_not_invented(self):
        report, tl = self.assemble(transcripts={}, style='auto', target=10)
        self.assertEqual(report['mode'], 'visual-energy')
        self.assertFalse(report['subtitles']['available'])
        self.assertTrue(report['subtitles']['reason'])
        self.assertEqual(tl['tracks']['captions'], [])
        self.assertEqual(tl['tracks']['text'], [])
        self.assertTrue(all(not c['ramp'] for c in tl['tracks']['video']))   # speech unknown: no ramps
        self.assertLessEqual(timeline.duration(tl), 11)
        self.assertIn('heuristic', report['style']['reason'])

    def test_broll_over_long_speech_and_ramp_only_without_audio(self):
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=30:duration=6', '-c:v', 'libx264', '-preset', 'ultrafast',
               '-pix_fmt', 'yuv420p', self.inp / 'b.mp4')
        long = {'language': 'en', 'segments': [sentence(
            2.0, 'We measured every single export carefully because quality problems hide in places nobody checks before publishing anything online.',
            word=0.35)]}
        report = autoedit.assemble('bbbbbbbbbbbb', ['talk.mp4', 'b.mp4'], style='talking-head', target=20,
                                   transcripts={'talk.mp4': long})
        tl = timeline.load('bbbbbbbbbbbb')
        self.assertEqual([f['role'] for f in report['files']], ['a-roll', 'b-roll'])
        self.assertEqual(len(tl['tracks']['overlay']), 1)
        over = tl['tracks']['overlay'][0]
        self.assertEqual((over['file'], over['layout'], over['volume']), ('b.mp4', 'full', 0.0))
        self.assertTrue(1.5 <= over['out'] - over['in'] <= 3)
        self.assertTrue(all(c['file'] == 'talk.mp4' for c in tl['tracks']['video']))
        only = autoedit.assemble('cccccccccccc', ['b.mp4'], target=5, transcripts={})
        clips = timeline.load('cccccccccccc')['tracks']['video']
        self.assertEqual(only['speed_ramps'], sum(1 for c in clips if c['ramp']))
        self.assertTrue(all(c['ramp'] == {'from': 1.0, 'to': 1.6} for c in clips if c['ramp']))

    def test_social_copy_is_grounded(self):
        _, tl = self.assemble()
        data = social.package_copy(tl, brief='Assemble this for Instagram')
        self.assertEqual(data['generated_by'], 'template')
        self.assertTrue(data['post_caption'].startswith('Why do most videos fail in 3 seconds?'))
        self.assertEqual(data['cta'], social.CTA['en'])
        spoken = {t for w in ALL_WORDS for t in autoedit._tokens(w['word'])}
        self.assertLessEqual(len(data['hashtags']), 5)
        self.assertEqual(data['hashtags'][0], '#reels')
        self.assertTrue(all(h == '#reels' or h[1:] in spoken for h in data['hashtags']), data['hashtags'])
        applied = social.apply('aaaaaaaaaaaa')
        meta = timeline.load('aaaaaaaaaaaa')['meta']
        self.assertEqual(meta['post_caption'], applied['post_caption'])
        self.assertGreaterEqual(meta['cover_time'], 0.3)
        last = self.events('aaaaaaaaaaaa')[-1]
        self.assertEqual((last['origin'], last['agent'], last['op']['op']), ('stage', 'scriptwriter', 'set_meta'))
        ru = dict(tl, language='ru')
        self.assertEqual(social.package_copy(ru)['cta'], social.CTA['ru'])


class JobsTest(Base):
    def test_state_recovery_resume(self):
        job = jobs.create({'mode': 'render'})
        self.assertEqual(jobs.state(job)['status'], 'created')
        self.assertFalse(jobs.resumable(job))
        jobs.set_stage(job, 'analyze', 'done')
        jobs.set_stage(job, 'render', 'running')
        dead = subprocess.Popen(['true'])
        dead.wait()
        jobs.set_status(job, 'running', pid=dead.pid)
        self.assertEqual(jobs.recover_on_startup(), [job])
        state = jobs.state(job)
        self.assertEqual((state['status'], state['stages']['render']['status'], state['stages']['analyze']['status']),
                         ('interrupted', 'interrupted', 'done'))
        self.assertTrue(jobs.resumable(job))
        self.assertEqual(self.events(job)[-1]['action'], 'job.interrupted')
        self.assertEqual(jobs.recover_on_startup(), [])
        # a live pid that is not this job's worker (pid reuse) is not trusted
        jobs.set_status(job, 'running', pid=os.getpid())
        self.assertEqual(jobs.recover_on_startup(), [job])
        self.assertEqual([s['job'] for s in jobs.list_jobs()], [job])
        jobs.set_request(job, {'mode': 'render', 'quality': 'full'})
        self.assertEqual(jobs.state(job)['status'], 'queued')
        with self.assertRaises(ValueError):
            jobs.set_stage(job, 'nonsense', 'done')


@unittest.skipUnless(importlib.util.find_spec('studio.render'), 'studio.render not available')
class WorkerTest(Base):
    def setUp(self):
        super().setUp()
        tone_clip(self.inp / 'raw.mp4', 8, [(0.5, 3), (4, 7)])

    def request(self, **kw):
        base = {'mode': 'auto', 'files': ['raw.mp4'], 'brief': 'Assemble this for Instagram', 'style': 'auto',
                'format': '9:16', 'duration': 5, 'language': 'auto', 'quality': 'preview', 'transcribe': False,
                'pace': None}
        return {**base, **kw}

    def test_end_to_end_and_resume(self):
        job = jobs.create(self.request())
        self.assertEqual(worker.main(job), 0)
        state = jobs.state(job)
        self.assertEqual(state['status'], 'done')
        self.assertEqual({s['status'] for s in state['stages'].values()}, {'done'})
        output = self.out / state['output']
        meta = e.probe(output)
        self.assertEqual((meta['width'], meta['height']), (540, 960))
        self.assertAlmostEqual(meta['duration'], timeline.duration(timeline.load(job)), delta=0.3)
        actions = [r['action'] for r in self.events(job)]
        for action in ('job.started', 'analysis.finished', 'transcribe.skipped', 'timeline.created', 'render.started', 'job.complete'):
            self.assertIn(action, actions)
        self.assertFalse([r for r in self.events(job) if r['origin'] == 'claude'])
        self.assertTrue(timeline.load(job)['meta']['post_caption'])
        version = timeline.load(job)['version']
        self.assertEqual(worker.main(job, resume=True), 0)
        self.assertEqual(timeline.load(job)['version'], version)     # edit not repeated
        self.assertEqual([r['action'] for r in self.events(job)].count('render.started'), 1)

    def test_failure_is_recorded(self):
        job = jobs.create(self.request(files=['missing.mp4']))
        self.assertEqual(worker.main(job), 1)
        state = jobs.state(job)
        self.assertEqual((state['status'], state['stages']['analyze']['status']), ('failed', 'failed'))
        actions = [r['action'] for r in self.events(job)]
        self.assertIn('job.failed', actions)
        self.assertNotIn('job.complete', actions)
        self.assertTrue(jobs.resumable(job))
        self.assertEqual(list(self.out.iterdir()), [])

    def test_sigterm_cancels_then_resumes(self):
        job = jobs.create(self.request())
        with patch.object(autoedit, 'assemble', side_effect=lambda *a, **k: os.kill(os.getpid(), signal.SIGTERM)):
            self.assertEqual(worker.main(job), 130)
        self.assertEqual(jobs.state(job)['status'], 'cancelled')
        self.assertEqual(self.events(job)[-1]['action'], 'job.cancelled')
        self.assertEqual(worker.main(job, resume=True), 0)
        self.assertIn('job.resumed', [r['action'] for r in self.events(job)])
        self.assertEqual(jobs.state(job)['status'], 'done')


@unittest.skipUnless(analysis.whisper_available(), 'faster-whisper not installed in this interpreter')
class SpeechTest(Base):
    """Real transcription of synthetic (FFmpeg flite) English speech. Not a test on human speech."""

    def test_real_transcription_and_assembly(self):
        lines = ['Why do most videos fail in three seconds?', 'We tested the camera in a small room.']
        args = []
        for text in lines:
            args += ['-f', 'lavfi', '-i', f"flite=text='{text}':voice=slt"]
        ffmpeg(*args, '-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=30', '-filter_complex',
               '[0:a]apad=pad_dur=1[x];[x][1:a]concat=n=2:v=0:a=1[a]', '-map', '2:v', '-map', '[a]',
               '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest',
               self.inp / 'speech.mp4')
        try:
            data = analysis.transcribe('speech.mp4')
        except analysis.TranscriptionUnavailable as ex:
            self.skipTest(f'model not available offline: {ex}')
        text = ' '.join(s['text'] for s in data['segments']).lower()
        self.assertEqual(data['language'], 'en')
        for word in ('videos', 'seconds', 'camera', 'room'):
            self.assertIn(word, text)
        self.assertTrue(all(w['end'] >= w['start'] for s in data['segments'] for w in s['words']))
        report = autoedit.assemble('dddddddddddd', ['speech.mp4'], target=10)
        tl = timeline.load('dddddddddddd')
        self.assertEqual(report['mode'], 'transcript')
        self.assertTrue(report['subtitles']['available'])
        self.assertIn('videos', ' '.join(c['text'] for c in tl['tracks']['captions']).lower())


if __name__ == '__main__':
    unittest.main()
