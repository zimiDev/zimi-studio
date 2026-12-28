"""Timeline core: validation, ops, versioning, undo/redo and event attribution."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import engine as e
from studio import timeline as T

JOB = 'abcdef123456'


@unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required')
class TimelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.dirs = {k: root / k for k in ('input', 'output', 'projects', 'library')}
        for p in cls.dirs.values():
            p.mkdir()
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=30', '-f', 'lavfi',
                        '-i', 'sine=frequency=440:sample_rate=48000', '-t', '6', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                        '-c:a', 'aac', '-shortest', str(cls.dirs['input'] / 'a.mp4')], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.p = patch.multiple(e, INPUT=self.dirs['input'], OUTPUT=self.dirs['output'], PROJECTS=self.dirs['projects'],
                                LIBRARY=self.dirs['library'], CACHE=self.dirs['projects'] / '.cache')
        self.p.start()
        shutil.rmtree(self.dirs['projects'] / JOB, ignore_errors=True)
        T.create(JOB, T.empty(JOB), {'origin': 'user'})

    def tearDown(self):
        self.p.stop()

    def op(self, **op):
        return T.apply_op(JOB, op, {'origin': 'claude', 'agent': 'editor', 'agent_id': 'a1b2'})

    def events(self):
        return [json.loads(x) for x in (self.dirs['projects'] / JOB / 'events.jsonl').read_text().splitlines()]

    def test_add_trim_split_move_delete(self):
        tl, ev = self.op(op='add_clip', file='a.mp4', **{'in': 0, 'out': 4})
        vid = ev['target']
        self.assertEqual(ev['origin'], 'claude')
        self.assertEqual(ev['agent'], 'editor')
        self.assertEqual(ev['op']['op'], 'add_clip')
        self.op(op='add_clip', file='a.mp4', **{'in': 4, 'out': 6})
        tl, _ = self.op(op='trim_clip', id=vid, **{'in': 0.5, 'out': 3.5})
        self.assertEqual((tl['tracks']['video'][0]['in'], tl['tracks']['video'][0]['out']), (0.5, 3.5))
        tl, ev = self.op(op='split_clip', id=vid, at=1.0)
        self.assertEqual(len(tl['tracks']['video']), 3)
        self.assertEqual(tl['tracks']['video'][1]['in'], 1.5)
        self.assertAlmostEqual(T.duration(tl), 5.0, places=2)
        tl, _ = self.op(op='move_clip', id=ev['op']['new_id'], index=0)
        self.assertEqual(tl['tracks']['video'][0]['id'], ev['op']['new_id'])
        tl, _ = self.op(op='delete_item', id=vid)
        self.assertEqual(len(tl['tracks']['video']), 2)

    def test_rejects_invalid(self):
        for bad in ({'op': 'add_clip', 'file': '../x.mp4', 'in': 0, 'out': 1},
                    {'op': 'add_clip', 'file': 'a.mp4', 'in': 0, 'out': 60},
                    {'op': 'add_clip', 'file': 'a.mp4', 'in': 2, 'out': 2.05},
                    {'op': 'nope'},
                    {'op': 'add_text', 'text': 'x' * 500, 'start': 0},
                    {'op': 'add_text', 'text': 'ok', 'start': float('nan')}):
            with self.assertRaises(ValueError):
                T.apply_op(JOB, bad, {'origin': 'user'})
        with self.assertRaises(ValueError):
            T.apply_op(JOB, {'op': 'set_meta', 'hook': 'x'}, {'origin': 'robot'})
        self.assertEqual(T.load(JOB)['version'], 1)  # nothing persisted

    def test_transitions_overlap_and_speed(self):
        _, a = self.op(op='add_clip', file='a.mp4', **{'in': 0, 'out': 3})
        _, b = self.op(op='add_clip', file='a.mp4', **{'in': 3, 'out': 6})
        tl, _ = self.op(op='set_speed', id=a['target'], speed=2)
        self.assertAlmostEqual(T.item_duration(tl['tracks']['video'][0]), 1.5)
        tl, _ = self.op(op='set_transition', id=b['target'], type='cut')
        self.assertEqual(T.video_layout(tl), [(0.0, 1.5), (1.5, 4.5)])
        tl, _ = self.op(op='set_speed', id=a['target'], **{'from': 1, 'to': 2})
        self.assertAlmostEqual(T.item_duration(tl['tracks']['video'][0]), 2.0)

    def test_undo_redo_versions(self):
        _, ev = self.op(op='add_clip', file='a.mp4', **{'in': 0, 'out': 3})
        tl, _ = self.op(op='trim_clip', id=ev['target'], out=2)
        v = tl['version']
        tl, _ = T.apply_op(JOB, {'op': 'undo'}, {'origin': 'user'})
        self.assertEqual(tl['tracks']['video'][0]['out'], 3)
        self.assertGreater(tl['version'], v)
        tl, _ = T.apply_op(JOB, {'op': 'redo'}, {'origin': 'user'})
        self.assertEqual(tl['tracks']['video'][0]['out'], 2)
        with self.assertRaises(ValueError):
            T.apply_op(JOB, {'op': 'redo'}, {'origin': 'user'})

    def test_text_captions_keyframes_meta(self):
        _, ev = self.op(op='add_clip', file='a.mp4', **{'in': 0, 'out': 4})
        self.op(op='add_text', text='Hook line', start=0, duration=2, position='top')
        tl, _ = self.op(op='set_captions', items=[{'start': 0.2, 'end': 1.0, 'text': 'Hello there',
                                                   'words': [{'start': 0.2, 'end': 0.5, 'word': 'Hello'}, {'start': 0.55, 'end': 1.0, 'word': 'there'}]}])
        self.assertEqual(len(tl['tracks']['captions']), 1)
        with self.assertRaises(ValueError):
            self.op(op='set_captions', items=[{'start': 0, 'end': 2, 'text': 'a'}, {'start': 1, 'end': 3, 'text': 'b'}])
        tl, _ = self.op(op='set_keyframes', id=ev['target'], prop='scale', keys=[{'t': 0, 'v': 1}, {'t': 3.9, 'v': 1.2}])
        self.assertEqual(len(tl['tracks']['video'][0]['keyframes']['scale']), 2)
        with self.assertRaises(ValueError):
            self.op(op='set_keyframes', id=ev['target'], prop='scale', keys=[{'t': 2, 'v': 1}, {'t': 1, 'v': 1.2}])
        tl, _ = self.op(op='set_meta', post_caption='Caption', cta='Follow', cover_time=1.0)
        self.assertEqual(tl['meta']['cta'], 'Follow')

    def test_event_log_records_every_op(self):
        self.op(op='add_clip', file='a.mp4', **{'in': 0, 'out': 2})
        self.op(op='set_project', style='documentary')
        acts = [(r['action'], r['origin']) for r in self.events()]
        self.assertEqual(acts, [('timeline.created', 'user'), ('timeline.op', 'claude'), ('timeline.op', 'claude')])

    def test_from_plan_migration(self):
        plan = {'style': 'saas-demo', 'format': '9:16', 'clips': [
            {'file': 'a.mp4', 'start': 0, 'duration': 2, 'title': 'Hi', 'captions': [{'start': 0.1, 'end': 1, 'text': 'x'}]},
            {'file': 'a.mp4', 'start': 2, 'duration': 2, 'transition': 'fade-black'}]}
        tl = T.validate(T.from_plan(JOB, plan))
        self.assertEqual(tl['tracks']['captions'][0]['start'], 0.1)
        self.assertEqual(tl['tracks']['text'][0]['text'], 'Hi')


if __name__ == '__main__':
    unittest.main()
