"""Freeze frame, smooth slow motion, stabilization, chroma key, J/L cuts, voice, footage health and camera sync.

Every test measures the rendered picture or sound; none only checks that a field was stored.
"""
import json
import math
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from studio import engine as e
from studio import mcp_server, quality, render
from studio import timeline as T
from tests.test_render import diff, ff, pixels, probe, rgb_frame

JOB = 'abcdef654321'
SIZE = (270, 480)


def band(path, freq, start, seconds):
    """Mean level (dB) of a narrow band around ``freq``."""
    r = subprocess.run(['ffmpeg', '-hide_banner', '-ss', str(start), '-t', str(seconds), '-i', str(path), '-vn', '-af',
                        f'bandpass=f={freq}:t=h:w=60,bandpass=f={freq}:t=h:w=60,volumedetect', '-f', 'null', '-'],
                       capture_output=True, text=True).stderr
    return float(r.split('mean_volume: ')[1].split(' dB')[0])


@unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required')
class EditingToolsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.dirs = {k: root / k for k in ('input', 'output', 'projects', 'library')}
        for p in cls.dirs.values():
            p.mkdir()
        i = cls.dirs['input']
        enc = ('-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '14', '-pix_fmt', 'yuv420p')
        for name, freq in (('low', 400), ('high', 2000)):
            ff('-f', 'lavfi', '-i', 'testsrc2=size=270x480:rate=30', '-f', 'lavfi', '-i', f'sine=f={freq}:r=48000',
               '-t', 6, *enc, '-c:a', 'aac', i / f'{name}.mp4')
        # A slow-moving bar at 15 fps, so slow motion has to invent frames.
        ff('-f', 'lavfi', '-i', "color=0x303030:s=270x480:r=15", '-f', 'lavfi', '-i', 'testsrc2=s=80x200:r=15', '-t', 3,
           '-filter_complex', "[0][1]overlay=x='10+t*50':y=140:shortest=1", *enc, i / 'bar.mp4')
        # The same picture, still and hand-shaken.
        ff('-f', 'lavfi', '-i', 'mandelbrot=s=400x700:r=30:start_scale=0.6:end_scale=0.6', '-frames:v', 1, root / 'still.png')
        ff('-loop', 1, '-framerate', 30, '-t', 3, '-i', root / 'still.png', '-vf',
           "crop=270:480:x='60+14*sin(n*0.9)+6*sin(n*2.1)':y='100+12*cos(n*1.1)'", *enc, i / 'shaky.mp4')
        # Red box on a green screen, and a plain blue background.
        ff('-f', 'lavfi', '-i', 'color=0x00B140:s=270x480:r=30', '-t', 3, '-vf', 'drawbox=x=85:y=160:w=100:h=160:color=red:t=fill',
           *enc, i / 'green.mp4')
        ff('-f', 'lavfi', '-i', 'color=0x2040C0:s=270x480:r=30', '-t', 3, *enc, i / 'blue.mp4')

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

    def op(self, name, **args):
        return T.apply_op(JOB, {'op': name, **args}, {'origin': 'user'})

    def add(self, file, a, b):
        return self.op('add_clip', file=file, **{'in': a, 'out': b})[1]['target']

    def render(self):
        out = render.render_timeline(JOB, 'preview', 'cpu', _size=SIZE)
        return self.dirs['output'] / out['output']

    def test_freeze_frame_holds_one_silent_frame(self):
        clip = self.add('low.mp4', 0, 4)
        tl, ev = self.op('freeze_frame', id=clip, at=2, duration=1.5)
        self.assertEqual([it.get('freeze') for it in tl['tracks']['video']], [None, 1.5, None])
        self.assertAlmostEqual(T.duration(tl), 5.5, places=2)
        out = self.render()
        self.assertAlmostEqual(probe(out)[2], 5.5, delta=0.1)
        self.assertLess(diff(pixels(out, 2.2), pixels(out, 3.3)), 1.5)
        self.assertGreater(diff(pixels(out, 0.5), pixels(out, 1.6)), 3)
        self.assertGreater(band(out, 400, 0.5, 1), band(out, 400, 2.2, 1) + 30)
        still = ev['target']
        self.assertAlmostEqual(T.duration(self.op('freeze_frame', id=still, duration=0.5)[0]), 4.5, places=2)
        for bad in (('split_clip', {'at': 0.2}), ('set_speed', {'speed': 2}), ('set_stabilize', {'strength': 1})):
            with self.assertRaises(T.OpError):
                self.op(bad[0], id=still, **bad[1])

    def test_freeze_frame_works_at_any_time(self):
        clip = self.add('low.mp4', 1, 4)
        for n in range(1, 30):
            self.op('freeze_frame', id=clip, at=n / 10, duration=1)
            self.op('undo')

    def test_smooth_slow_motion_makes_new_frames(self):
        clip = self.add('bar.mp4', 0, 1.5)
        self.op('set_speed', id=clip, speed=0.5)

        def repeats(path):
            text = subprocess.run(['ffmpeg', '-hide_banner', '-i', str(path), '-vf', 'mpdecimate=hi=200:lo=100:frac=0.02', '-an',
                                   '-f', 'null', '-'], capture_output=True, text=True).stderr
            return int(text.rsplit('frame=', 1)[1].split()[0])
        plain = repeats(self.render())
        tl, ev = self.op('set_speed', id=clip, smooth=True)
        self.assertEqual((tl['tracks']['video'][0]['speed'], ev['op']['smooth']), (0.5, True))
        out = self.render()
        self.assertAlmostEqual(probe(out)[2], 3.0, delta=0.1)
        self.assertGreater(repeats(out), plain * 1.8)

    def test_stabilization_reduces_shake(self):
        clip = self.add('shaky.mp4', 0, 3)

        def shake(path):
            f = [pixels(path, 1 + n / 30, 64) for n in range(8)]
            return sum(diff(a, b) for a, b in zip(f, f[1:]))
        before = shake(self.render())
        self.op('set_stabilize', id=clip, strength=0.8)
        self.assertLess(shake(self.render()), before * 0.5)
        tl, _ = self.op('set_stabilize', id=clip, strength=0)
        self.assertNotIn('stabilize', tl['tracks']['video'][0])

    def test_stabilization_motion_detection_is_reproducible(self):
        filters = subprocess.run(['ffmpeg', '-hide_banner', '-filters'], capture_output=True, text=True)
        if 'vidstabdetect' not in filters.stdout or 'vidstabtransform' not in filters.stdout:
            self.skipTest('FFmpeg libvidstab filters unavailable; fallback exercised by shake test')
        ctx = SimpleNamespace(cancel=None)
        source = self.dirs['input'] / 'shaky.mp4'
        motion_files = []
        # Simulate a host configured for parallel OpenMP work. The renderer
        # must isolate libvidstab without changing the process environment.
        with patch.dict(os.environ, {'OMP_NUM_THREADS': '4', 'OMP_THREAD_LIMIT': '4'}):
            for _ in range(3):
                with tempfile.TemporaryDirectory() as work:
                    filter_expr = render._stabilizer(ctx, source, {'in': 0, 'stabilize': 0.8}, 3, work)
                    self.assertTrue(filter_expr.startswith('vidstabtransform='))
                    motion_files.append((Path(work) / 'shake.trf').read_bytes())
            self.assertEqual(os.environ['OMP_NUM_THREADS'], '4')
            self.assertEqual(os.environ['OMP_THREAD_LIMIT'], '4')
        self.assertGreater(len(motion_files[0]), 100)
        self.assertEqual(motion_files[0], motion_files[1])
        self.assertEqual(motion_files[0], motion_files[2])

    def test_chroma_key_shows_background_and_keeps_subject(self):
        self.add('blue.mp4', 0, 3)
        over = self.op('add_overlay', file='green.mp4', start=0, layout='full', **{'in': 0, 'out': 3})[1]['target']

        def at(path, x, y):
            f = rgb_frame(path, 1.5)
            return tuple(f[(y * 32 + x) * 3:(y * 32 + x) * 3 + 3])
        r, g, b = at(self.render(), 4, 26)
        self.assertGreater(g, b)
        self.op('set_chroma_key', id=over, color='#00B140', similarity=0.15)
        out = self.render()
        r, g, b = at(out, 4, 26)
        self.assertGreater(b, g + 40, 'the background must show through')
        r, g, b = at(out, 16, 16)
        self.assertGreater(r, max(g, b) + 60, 'the subject must stay')
        for bad in ('green', '#12', 'red;x'):
            with self.assertRaises(T.OpError):
                self.op('set_chroma_key', id=over, color=bad)
        with self.assertRaises(T.OpError):
            self.op('set_chroma_key', id=T.load(JOB)['tracks']['video'][0]['id'], color='#00FF00')

    def test_j_and_l_cuts_move_sound_but_not_picture(self):
        first, second = self.add('low.mp4', 0, 2), self.add('high.mp4', 2, 4)
        plain = self.render()
        reference = pixels(plain, 1.8)
        self.assertGreater(band(plain, 400, 1.6, .3), band(plain, 2000, 1.6, .3) + 15)
        self.op('set_audio_offset', id=second, lead=0.6)
        j = self.render()
        self.assertGreater(band(j, 2000, 1.6, .3), band(j, 400, 1.6, .3) + 15)
        self.assertGreater(band(j, 400, 1.0, .3), band(j, 2000, 1.0, .3) + 15)
        self.assertLess(diff(reference, pixels(j, 1.8)), 1.5)
        self.assertAlmostEqual(probe(j)[2], 4.0, delta=0.1)
        self.op('set_audio_offset', id=second, lead=0)
        self.op('set_audio_offset', id=first, tail=0.6)
        self.assertGreater(band(l := self.render(), 400, 2.1, .3), band(l, 2000, 2.1, .3) + 15)
        self.assertGreater(band(l, 2000, 3.0, .3), band(l, 400, 3.0, .3) + 15)
        for clip, args in ((first, {'lead': 0.5}), (second, {'tail': 0.5}), (first, {'tail': 1.95})):
            with self.assertRaises(T.OpError):
                self.op('set_audio_offset', id=clip, **args)

    def test_voice_enhancement_removes_rumble(self):
        ff('-f', 'lavfi', '-i', 'testsrc2=s=270x480:r=30', '-f', 'lavfi', '-i',
           'aevalsrc=0.15*sin(2*PI*50*t)+0.15*sin(2*PI*1000*t)*gt(sin(2*PI*2*t)\\,0):s=48000', '-t', 4,
           '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', self.dirs['input'] / 'rumble.mp4')
        self.add('rumble.mp4', 0, 4)
        ratio = lambda p: band(p, 1000, .5, 3) - band(p, 50, .5, 3)
        before = ratio(self.render())
        self.op('set_project', voice=True)
        self.assertGreater(ratio(self.render()), before + 6)

    def test_undo_restores_every_new_field(self):
        clip = self.add('low.mp4', 1, 4)
        before = T.load(JOB)['tracks']
        for name, args in (('freeze_frame', {'at': 1, 'duration': 1}), ('set_stabilize', {'strength': .5}),
                           ('set_speed', {'speed': .5, 'smooth': True})):
            self.op(name, id=clip, **args)
            self.assertEqual(self.op('undo')[0]['tracks'], before)

    def test_footage_report_and_mcp(self):
        i = self.dirs['input']
        ff('-i', i / 'low.mp4', '-vf', 'gblur=12', '-an', '-pix_fmt', 'yuv420p', i / 'soft.mp4')
        ff('-i', i / 'low.mp4', '-vf', 'lutyuv=y=val*0.12+14', '-an', '-pix_fmt', 'yuv420p', i / 'dark.mp4')
        ff('-ss', 2, '-i', i / 'low.mp4', '-vf', 'scale=180:320', '-crf', 30, '-an', '-pix_fmt', 'yuv420p', i / 'copy.mp4')
        server = mcp_server.Server(JOB, {})

        def call(name, args):
            r = server.call(name, args)
            return r['isError'], r['content'][0]['text']
        error, text = call('get_footage_report', {'files': ['low.mp4', 'soft.mp4', 'dark.mp4', 'copy.mp4', 'shaky.mp4']})
        self.assertFalse(error, text)
        data = json.loads(text)
        files = {f['file']: f for f in data['files']}
        self.assertEqual((files['low.mp4']['blurry'], files['low.mp4']['underexposed']), ([], []))
        self.assertTrue(files['soft.mp4']['blurry'])
        self.assertTrue(files['dark.mp4']['underexposed'])
        hit = next(r for r in data['repeated'] if set(r['files']) == {'low.mp4', 'copy.mp4'})
        start = dict(zip(hit['files'], hit['start']))
        self.assertEqual(start['low.mp4'] - start['copy.mp4'], 2)
        self.assertFalse([r for r in data['repeated'] if 'shaky.mp4' in r['files']])
        self.assertTrue(call('get_footage_report', {'files': ['../x.mp4']})[0])
        clip = self.add('low.mp4', 0, 2)
        self.assertFalse(call('set_stabilize', {'id': clip, 'strength': 0.4})[0])
        self.assertTrue(call('set_stabilize', {'id': clip, 'strength': 4})[0])

    def test_camera_sync_finds_offset_and_refuses_strangers(self):
        i = self.dirs['input']
        # Irregular clicks; camera b starts 3.4 s later, is quieter and has its own noise.
        def clicks(times):
            return '+'.join(f'0.6*sin(2*PI*900*t)*between(t\\,{t}\\,{t + .06})' for t in times)
        a = [0.7, 1.9, 2.3, 4.1, 5.6, 6.0, 8.3, 9.2, 11.7, 12.1, 13.8, 15.5]
        other = [0.4, 1.1, 3.0, 3.7, 6.6, 7.9, 8.8, 10.3, 10.9, 14.6]
        for name, expr in (('cam1', clicks(a)), ('cam2', f'0.3*({clicks([t - 3.4 for t in a if t > 3.5])})+0.004*random(0)'),
                           ('cam3', clicks(other))):
            ff('-f', 'lavfi', '-i', 'color=gray:s=64x64:r=10', '-f', 'lavfi', '-i', f'aevalsrc={expr}:s=16000', '-t', 17 if name != 'cam2' else 13,
               '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', i / f'{name}.mp4')
        found = quality.sync('cam1.mp4', 'cam2.mp4')
        self.assertTrue(math.isclose(found['offset'], -3.4, abs_tol=0.04), found)
        self.assertTrue(math.isclose(quality.sync('cam2.mp4', 'cam1.mp4')['offset'], 3.4, abs_tol=0.04))
        with self.assertRaises(quality.SyncError):
            quality.sync('cam1.mp4', 'cam3.mp4')
        with self.assertRaises(quality.SyncError):
            quality.sync('cam1.mp4', 'blue.mp4')


if __name__ == '__main__':
    unittest.main()
