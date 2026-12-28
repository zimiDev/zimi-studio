"""Reels-style story editing: subject crop, beat grid, sound design and kinetic titles."""
import array
import math
import subprocess
import tempfile
import unittest

from studio import reframe, render, sound, story, subtitles, timeline
from tests.test_automation import Base, ffmpeg

WIDTH = 0.3164


def subject(positions, step=0.5):
    """A track with one narrow subject at the given x (0..1) per sample."""
    columns = []
    for x in positions:
        cols = [0] * reframe.GW
        for c in range(int(x * reframe.GW) - 4, int(x * reframe.GW) + 4):
            if 0 <= c < reframe.GW:
                cols[c] = 900
        columns.append(cols)
    return {'step': step, 'columns': columns}


class CropPathTest(unittest.TestCase):
    def test_follows_smoothly_within_the_pan_limit(self):
        keys, info = reframe.crop_path(subject([0.3, 0.34, 0.38, 0.42, 0.46, 0.5, 0.54]), 0, 3.0, WIDTH)
        self.assertGreater(len(keys), 2)
        self.assertEqual(info['missed'], 0.0)
        limit = reframe.MAX_PAN / (1 - WIDTH)           # in crop-offset units per second
        for a, b in zip(keys, keys[1:]):
            self.assertGreater(b['t'], a['t'])
            self.assertLessEqual(abs(b['x'] - a['x']) / (b['t'] - a['t']), limit + 0.01)
            self.assertGreaterEqual(b['x'], a['x'] - 1e-6)

    def test_still_subject_is_held_and_a_jumping_one_falls_back_to_fit(self):
        keys, info = reframe.crop_path(subject([0.8] * 5), 0, 2.0, WIDTH)
        self.assertEqual(len(keys), 1)
        self.assertGreater(keys[0]['x'], 0.9)
        keys, info = reframe.crop_path(subject([0.1, 0.9] * 4), 0, 3.5, WIDTH)
        if keys is None:
            self.assertGreater(info['missed'], reframe.FIT_MISS)
        else:                                           # or it stays on one of the two
            self.assertEqual(len(keys), 1)


class BeatGridTest(unittest.TestCase):
    def test_slots_fill_the_grid_and_are_shorter_in_the_climax(self):
        for pace, total in (('fast', 60), ('balanced', 50), ('calm', 45)):
            spec = story.PACES[pace]
            acts = story.slots(total, pace)
            beats = [b for act in acts for b in act]
            self.assertEqual(sum(beats) + spec['hook'] + spec['final'], total, pace)
            self.assertTrue(all(spec['min'] <= b <= spec['max'] for b in beats), (pace, acts))
        fast = story.slots(60, 'fast')
        self.assertTrue(14 <= sum(map(len, fast)) + 2 <= 18, fast)
        self.assertLess(sum(fast[2]) / len(fast[2]), sum(fast[0]) / len(fast[0]))


class ReelsRenderTest(Base):
    def setUp(self):
        super().setUp()
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=30:duration=12', '-f', 'lavfi', '-i',
               'sine=frequency=440:duration=12:sample_rate=48000', '-c:v', 'libx264', '-preset', 'ultrafast',
               '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', self.inp / 'v.mp4')

    def make(self, **design):
        job = 'cccccccccccc'
        actor = {'origin': 'stage', 'agent': 'editor', 'agent_id': 'stage:editor'}
        timeline.create(job, timeline.empty(job, '9:16', 'fast-cut-reel'), actor)
        for a in (0, 4, 8):
            tl, _ = timeline.apply_op(job, {'op': 'add_clip', 'file': 'v.mp4', 'in': a + 0.5, 'out': a + 2.0}, actor)
        first = tl['tracks']['video'][0]['id']
        tl, _ = timeline.apply_op(job, {'op': 'set_reframe', 'id': first, 'fit': 'fill',
                                        'path': [{'t': 0, 'x': 0.1}, {'t': 1.5, 'x': 0.9}]}, actor)
        tl, _ = timeline.apply_op(job, {'op': 'add_text', 'text': 'Endi navbat quyonda', 'start': 1.5, 'duration': 2.0,
                                        'preset': 'kinetic-slam', 'position': 'lower'}, actor)
        tl, _ = timeline.apply_op(job, {'op': 'set_project', 'sound': {'bpm': 120, **design}}, actor)
        return job, tl

    def mix(self, job, tl):
        ctx = render._Ctx(job, tl, 'preview', 'cpu', None)
        paths = render._build_segments(ctx, range(len(ctx.items)), emit=False)
        with tempfile.TemporaryDirectory(dir=ctx.dir) as work:
            out = render._mix_audio(ctx, work, paths)
            with open(f'{work}/audio.txt') as fh:
                graph = fh.read()
            raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(out), '-ac', '1', '-ar', '8000', '-f', 'f32le', '-'],
                                 capture_output=True, check=True).stdout
        return ctx, paths, graph, array.array('f', raw)

    def test_hits_bed_crossfades_crop_path_and_titles(self):
        job, tl = self.make(bed=False, hits=True, riser=1.5, whoosh=[])
        ctx, paths, graph, samples = self.mix(job, tl)

        def rms(a, b):
            part = samples[int(a * 8000):int(b * 8000)]
            return math.sqrt(sum(x * x for x in part) / len(part))

        self.assertIn('afade=t=in:st=0:d=0.040', graph)
        self.assertIn('afade=t=out', graph)
        for cut in (1.5, 3.0):
            self.assertGreater(rms(cut, cut + 0.06), 1.5 * rms(cut + 0.5, cut + 0.9), cut)
        self.assertEqual(len(samples), 36000)
        _, _, with_bed, _ = self.mix(*self.make_bed(job))
        self.assertIn('aloop', with_bed)
        self.assertIn('[bed]', with_bed)

        self.assertIn("x='(iw-ow)*(", render._fit_filter(ctx, ctx.items[0]))
        ass = subtitles.build_ass(tl, ctx.w, ctx.h)
        for tag in ('\\fscx185', '\\frz-7', '\\frz2', '\\t(0,120,0.6', 'QUYONDA'):
            self.assertIn(tag, ass)

        result = render.render_timeline(job, 'preview', 'cpu')
        self.assertTrue(result['qa']['pass'], result['qa'])
        self.assertLessEqual(result['qa']['true_peak'], -1.0)

    def make_bed(self, job):
        actor = {'origin': 'stage', 'agent': 'audio', 'agent_id': 'stage:audio'}
        tl, _ = timeline.apply_op(job, {'op': 'set_project', 'sound': {'bpm': 120, 'bed': True}}, actor)
        return job, tl

    def test_user_music_replaces_the_bed(self):
        ffmpeg('-f', 'lavfi', '-i', 'sine=frequency=220:duration=6', self.inp / 'song.wav')
        job, tl = self.make(bed=True, hits=False, whoosh=[])
        tl, _ = timeline.apply_op(job, {'op': 'add_audio', 'file': 'song.wav', 'in': 0, 'out': 4.5, 'start': 0,
                                        'volume': 0.6}, {'origin': 'user'})
        _, _, graph, _ = self.mix(job, tl)
        self.assertNotIn('[bed]', graph)
        self.assertNotIn('sidechaincompress', graph)

    def test_sound_parts_and_bad_design(self):
        chains, labels = sound.parts({'hits': True, 'riser': 3.0}, [0, 1, 2], [2.0], 4 * 48000, True)
        self.assertEqual(len(labels), 3 + 1 + 1 + 1)
        job, _ = self.make()
        with self.assertRaises(ValueError):
            timeline.apply_op(job, {'op': 'set_project', 'sound': {'bpm': 5}}, {'origin': 'user'})


if __name__ == '__main__':
    unittest.main()
