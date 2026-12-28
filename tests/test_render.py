"""Real FFmpeg tests of the v0.3 render engine on synthetic footage."""
import json, os, re, shutil, subprocess, tempfile, threading, unittest
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

from studio import encoders, presets, render, subtitles
from studio import engine as e
from studio import timeline as T
from studio.catalog import STYLES

HAVE = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))
SMALL = (270, 480)
USER = {'origin': 'user'}


def ff(*args):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', *map(str, args)], check=True)


def pixels(path, at=None, size=32):
    """A frame as size x size grayscale bytes."""
    seek = [] if at is None else ['-ss', str(at)]
    return subprocess.run(['ffmpeg', '-v', 'error', *seek, '-i', str(path), '-frames:v', '1', '-vf',
                           f'scale={size}:{size},format=gray', '-f', 'rawvideo', '-'],
                          check=True, capture_output=True).stdout


def rgb_frame(path, at=None, size=32):
    seek = [] if at is None else ['-ss', str(at)]
    return subprocess.run(['ffmpeg', '-v', 'error', *seek, '-i', str(path), '-frames:v', '1', '-vf',
                           f'scale={size}:{size},format=rgb24', '-f', 'rawvideo', '-'],
                          check=True, capture_output=True).stdout


def diff(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a))


def probe(path):
    r = json.loads(e.run(['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', path]).stdout)
    v = next(s for s in r['streams'] if s['codec_type'] == 'video')
    return v['width'], v['height'], float(r['format']['duration']), any(s['codec_type'] == 'audio' for s in r['streams'])


def loudness(path):
    text = subprocess.run(['ffmpeg', '-hide_banner', '-i', str(path), '-vn', '-af', 'ebur128', '-f', 'null', '-'],
                          capture_output=True, text=True).stderr
    return float(re.search(r'\bI:\s+(-?[\d.]+) LUFS', text[text.rfind('Summary:'):]).group(1))


class PresetTest(unittest.TestCase):
    def test_registries(self):
        self.assertEqual(len(presets.STYLE_PRESETS), 58)
        self.assertEqual(set(presets.STYLE_PRESETS), set(STYLES))
        self.assertIn('cut', presets.TRANSITION_IDS)
        self.assertIn('title', presets.TEXT_PRESET_IDS)
        self.assertIn('clean', presets.CAPTION_PRESET_IDS)
        for p in presets.STYLE_PRESETS.values():
            self.assertIn(p['text_preset'], presets.TEXT_PRESET_IDS)
            self.assertIn(p['caption_preset'], presets.CAPTION_PRESET_IDS)
            self.assertIn(p['transition'], presets.TRANSITION_IDS)
            self.assertTrue(set(p['effects']) <= set(presets.EFFECT_IDS))
        json.dumps(presets.describe())

    def test_every_style_is_distinct_in_two_dimensions(self):
        dims = ('grade', 'fit', 'accent', 'font_family', 'text_preset', 'caption_preset', 'caption_position',
                'transition', 'effects', 'overlay')
        for a, b in combinations(presets.STYLE_PRESETS.values(), 2):
            self.assertGreaterEqual(sum(a[d] != b[d] for d in dims), 2, (a['id'], b['id']))

    def test_encoder_args(self):
        for name, codec in (('cpu', 'libx264'), ('nvenc', 'h264_nvenc'), ('vaapi', 'h264_vaapi'), ('qsv', 'h264_qsv')):
            for quality in ('preview', 'full', 'segment'):
                self.assertIn(codec, encoders.video_args(name, quality))
        self.assertIn('18', encoders.video_args('cpu', 'full'))
        self.assertIn('veryfast', encoders.video_args('cpu', 'preview'))
        self.assertIn('-vaapi_device', encoders.global_args('vaapi'))
        self.assertTrue(encoders.detect()['cpu'])
        with patch.object(encoders, '_CACHE', {'cpu': True, 'nvenc': False, 'vaapi': False, 'qsv': False}):
            self.assertEqual(encoders.resolve('auto'), 'cpu')
            self.assertEqual(encoders.resolve('nvenc'), 'cpu')

    def test_escape_and_two_line_pages(self):
        self.assertNotIn('{', subtitles.escape('{\\b1}x').replace('\\{', ''))
        tl = {'style': 'talking-head', 'brand': None, 'caption_style': None, 'tracks': {'captions': [
            {'start': 0, 'end': 9, 'words': [], 'text': 'one two three four five six seven eight nine ten ' * 5}]}}
        pages = subtitles.caption_pages(tl, 1080, 1920)
        self.assertGreater(len(pages), 1)
        self.assertTrue(all(len(p['lines']) <= 2 for p in pages))
        self.assertEqual(pages[0]['start'], 0)
        self.assertEqual(pages[-1]['end'], 9)


@unittest.skipUnless(HAVE, 'FFmpeg required')
class RenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.dirs = {k.upper(): root / k for k in ('input', 'output', 'projects', 'library')}
        for d in cls.dirs.values():
            d.mkdir()
        cls.patch = patch.multiple(e, **cls.dirs)
        cls.patch.start()
        inp = cls.dirs['INPUT']
        x264 = ['-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '20', '-pix_fmt', 'yuv420p']

        def clip(name, src, tone=None):
            audio = ['-f', 'lavfi', '-i', f'sine=frequency={tone}:sample_rate=48000', '-c:a', 'aac'] if tone else []
            ff('-f', 'lavfi', '-i', src, *audio, '-t', '5', *x264, inp / name)

        clip('a.mp4', 'testsrc2=size=640x360:rate=30', 300)
        clip('silent.mp4', 'smptehdbars=size=640x360:rate=30')
        clip('wide.mp4', 'testsrc2=size=1920x1080:rate=30', 500)
        clip('tall.mp4', 'testsrc2=size=720x1280:rate=30', 420)
        ff('-f', 'lavfi', '-i', 'sine=frequency=880:sample_rate=48000', '-t', '8', inp / 'music.wav')
        brand = cls.dirs['LIBRARY'] / 'brands' / 'acme'
        brand.mkdir(parents=True)
        ff('-f', 'lavfi', '-i', 'color=red:s=200x100,format=rgba', '-frames:v', '1', brand / 'logo.png')
        (brand / 'brand.json').write_text(json.dumps({
            'name': 'Acme', 'colors': {'primary': '#FF3366'}, 'font_family': 'DejaVu Sans',
            'logo': 'logo.png', 'logo_position': 'tr'}))
        shutil.copy(brand / 'logo.png', inp / 'logo.png')

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()
        cls.tmp.cleanup()

    _n = 0

    def project(self, clips, style='talking-head', fmt='9:16', ops=()):
        RenderTest._n += 1
        job = f'{RenderTest._n:012x}'
        tl = T.empty(job, fmt, style)
        for c in clips:
            extra = dict(c[3]) if len(c) > 3 else {}
            tl['tracks']['video'].append(T.video_item(c[0], c[1], c[2], **extra))
        T.create(job, tl, USER)
        for op in ops:
            T.apply_op(job, op, USER)
        return job, T.load(job)

    def events(self, job):
        return [json.loads(x) for x in (e.PROJECTS / job / 'events.jsonl').read_text().splitlines()]

    def test_a_full_composite(self):
        def tr(kind, d=0.4):
            return {'transition': {'type': kind, 'duration': d}}
        words = [{'start': 0.3 + i * 0.4, 'end': 0.65 + i * 0.4, 'word': w} for i, w in enumerate('This is a real caption test'.split())]
        job, tl = self.project(
            [('a.mp4', 0, 2), ('silent.mp4', 0, 2, tr('fadeblack')), ('tall.mp4', 0, 2, tr('slideleft')),
             ('wide.mp4', 0, 2, tr('zimi-iris'))],
            ops=[{'op': 'add_text', 'text': 'Studio {test} \\ title', 'start': 0.2, 'duration': 2, 'preset': 'title'},
                 {'op': 'set_captions', 'items': [{'start': 0.3, 'end': 2.7, 'text': 'This is a real caption test', 'words': words}],
                  'style': 'karaoke'},
                 {'op': 'add_overlay', 'file': 'wide.mp4', 'in': 0, 'out': 2, 'start': 2.5, 'layout': 'pip-tr', 'volume': 0.2},
                 {'op': 'add_overlay', 'file': 'logo.png', 'duration': 1.5, 'start': 1.0, 'layout': 'pip-bl'},
                 {'op': 'add_audio', 'file': 'music.wav', 'in': 0, 'out': 6.8, 'volume': 0.4},
                 {'op': 'set_project', 'brand': 'acme', 'denoise': True},
                 {'op': 'set_meta', 'cover_text': 'Cover headline', 'post_caption': 'Post text'}])
        result = render.render_timeline(job, 'preview', _size=SMALL)
        out = e.OUTPUT / result['output']
        self.assertEqual(result['output'], f'{job}.preview.mp4')
        w, h, length, audio = probe(out)
        self.assertEqual((w, h), SMALL)
        self.assertAlmostEqual(length, T.duration(tl), delta=0.15)
        self.assertAlmostEqual(T.duration(tl), 6.8, delta=0.01)
        self.assertTrue(audio)
        self.assertAlmostEqual(loudness(out), -14, delta=1.5)
        self.assertTrue(result['qa']['pass'], result['qa'])
        for ext in ('jpg', 'srt', 'ass', 'json', 'csv', 'xml', 'txt', 'qa.json'):
            self.assertTrue((e.OUTPUT / f'{job}.{ext}').is_file(), ext)
        events = self.events(job)
        self.assertEqual(events[-1]['action'], 'complete')
        self.assertFalse([x for x in events if x['action'] != 'timeline.op' and x['action'] != 'timeline.created' and x['origin'] != 'stage'])
        rendered = [x for x in events if x['action'] == 'segment.rendered']
        self.assertEqual(len(rendered), 4)
        self.assertTrue(all(64 <= len(x['waveform']) <= 200 for x in rendered))
        self.assertTrue(all((e.PROJECTS / job / 'segments' / x['preview']).is_file() for x in rendered))
        progress = [x['progress'] for x in events if x['action'] == 'render.progress']
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(progress[-1], 100)

        # (f) cache: a second render must not re-encode any segment
        segments = e.PROJECTS / job / 'segments'
        before = {p.name: p.stat().st_mtime_ns for p in segments.iterdir()}
        render.render_timeline(job, 'preview', _size=SMALL)
        self.assertEqual(before, {p.name: p.stat().st_mtime_ns for p in segments.iterdir()})
        self.assertTrue(all(x['cached'] for x in self.events(job)[len(events):] if x['action'] == 'segment.rendered'))

        # (i) still frames, including inside a transition
        for t in (0.5, 1.8, 6.7):
            still = render.render_frame(job, t, _size=SMALL)
            self.assertTrue(still.is_file())
            self.assertLess(diff(pixels(still), pixels(out, at=t)), 9, t)

    def segment_check(self, item):
        job, tl = self.project([('tall.mp4', 0, 1, item)])
        ctx = render._Ctx(job, tl, 'preview', 'cpu', None, SMALL)
        path = render._build_segments(ctx, [0], emit=False)[0]
        w, h, length, audio = probe(path)
        self.assertEqual((w, h, audio), (*SMALL, True), item)
        self.assertAlmostEqual(length, 1.0, delta=0.08)
        return path

    def test_b_every_effect(self):
        frames = {}
        with ThreadPoolExecutor(4) as pool:
            for name, path in zip(presets.EFFECT_IDS, pool.map(
                    lambda n: self.segment_check({'effect': n}), presets.EFFECT_IDS)):
                frames[name] = [rgb_frame(path, at, 96) for at in (0.03, 0.5, 0.95)]
        for name in presets.EFFECT_IDS[1:]:  # each effect visibly changes the picture
            self.assertGreater(max(diff(a, b) for a, b in zip(frames[name], frames['none'])), 0.8, name)

    def test_c_every_transition(self):
        def one(kind):
            d = 0 if kind == 'cut' else 0.4
            job, tl = self.project([('tall.mp4', 0, 1), ('silent.mp4', 0, 1, {'transition': {'type': kind, 'duration': d}})])
            ctx = render._Ctx(job, tl, 'preview', 'cpu', None, SMALL)
            still = e.PROJECTS / job / 'mid.jpg'
            paths = render._build_segments(ctx, [0, 1], emit=False)
            render._still(ctx, paths, 1.0 - d / 2 if d else 0.5, still)
            out = e.PROJECTS / job / 't.mp4'
            with tempfile.TemporaryDirectory() as work:
                inputs, parts = render._video_graph(ctx, work, paths, [0, 1])
                render._ffmpeg([*inputs, *render._graph(work, 'g.txt', parts), '-map', '[vout]', '-c:v', 'libx264',
                                '-preset', 'ultrafast', out], cwd=work)
            self.assertAlmostEqual(probe(out)[2], T.duration(tl), delta=0.05, msg=kind)
            return pixels(still)
        with ThreadPoolExecutor(4) as pool:
            frames = dict(zip(presets.TRANSITION_IDS, pool.map(one, presets.TRANSITION_IDS)))
        self.assertEqual(len(frames), len(presets.TRANSITION_IDS))

    def test_d_every_text_and_caption_preset(self):
        job, _ = self.project([('silent.mp4', 0, 2)])
        base = pixels(render.render_frame(job, 1.0, _size=SMALL), size=96)
        for preset in presets.TEXT_PRESET_IDS:
            T.apply_op(job, {'op': 'add_text', 'text': 'Readable test title', 'start': 0, 'duration': 2,
                             'preset': preset, 'position': 'center'}, USER)
            still = render.render_frame(job, 1.7, _size=SMALL)
            self.assertGreater(diff(base, pixels(still, size=96)), 0.5, preset)
            T.apply_op(job, {'op': 'undo'}, USER)
        for preset in presets.CAPTION_PRESET_IDS:
            T.apply_op(job, {'op': 'set_captions', 'style': preset, 'items': [
                {'start': 0, 'end': 2, 'text': 'Every caption preset must render on screen'}]}, USER)
            still = render.render_frame(job, 1.15, _size=SMALL)
            self.assertGreater(diff(base, pixels(still, size=96)), 0.25, preset)

    def test_e_every_style(self):
        def one(style):
            job, tl = self.project([('wide.mp4', 1, 2.5)], style=style, ops=[
                {'op': 'add_text', 'text': 'Style preview', 'start': 0, 'duration': 1.5,
                 'preset': presets.STYLE_PRESETS[style]['text_preset'],
                 'position': 'lower' if presets.STYLE_PRESETS[style]['text_preset'] == 'lower-third' else 'top'},
                {'op': 'set_captions', 'items': [{'start': 0, 'end': 1.5, 'text': 'Captions in this look'}]}])
            result = render.render_timeline(job, 'preview', _size=SMALL)
            out = e.OUTPUT / result['output']
            self.assertEqual(probe(out)[:2], SMALL)
            still = e.OUTPUT / f'style-{style}.png'
            ff('-ss', '0.75', '-i', out, '-frames:v', '1', still)
            return rgb_frame(still)
        with ThreadPoolExecutor(3) as pool:
            frames = dict(zip(STYLES, pool.map(one, STYLES)))
        for a, b in combinations(frames, 2):
            self.assertNotEqual(frames[a], frames[b], (a, b))
        sheet = os.environ.get('ZIMI_CONTACT_SHEET')
        if sheet:
            listing = Path(self.tmp.name) / 'sheet'
            listing.mkdir(exist_ok=True)
            for n, style in enumerate(STYLES):
                shutil.copy(e.OUTPUT / f'style-{style}.png', listing / f'{n:03}.png')
            ff('-i', listing / '%03d.png', '-vf', 'tile=10x6:padding=6:color=white', '-frames:v', '1', sheet)

    def test_g_speed_and_ramp(self):
        job, tl = self.project([('a.mp4', 0, 4, {'speed': 2.0}), ('a.mp4', 0, 3, {'ramp': {'from': 0.5, 'to': 2.5}}),
                                ('a.mp4', 0, 0.5, {'speed': 0.25})])
        self.assertEqual(T.duration(tl), 6.0)
        result = render.render_timeline(job, _size=SMALL)
        self.assertAlmostEqual(probe(e.OUTPUT / result['output'])[2], 6.0, delta=0.15)
        ctx = render._Ctx(job, tl, 'preview', 'cpu', None, SMALL)
        paths = render._build_segments(ctx, [0, 1], emit=False)
        self.assertAlmostEqual(probe(paths[0])[2], 2.0, delta=0.08)
        self.assertAlmostEqual(probe(paths[1])[2], 2.0, delta=0.08)
        # the ramp starts slow and ends fast: compare with the source at the predicted times
        def best(at, expected):
            frame = pixels(paths[1], at=at, size=64)
            return diff(frame, pixels(paths_src(expected), size=64))
        def paths_src(t):
            still = e.PROJECTS / job / f'src{t}.png'
            ff('-ss', t, '-i', e.INPUT / 'a.mp4', '-vf',
               "scale=270:480:force_original_aspect_ratio=increase,crop=270:480," + ctx.style['grade'],
               '-frames:v', '1', still)
            return still
        # s(t) = 0.5t + 0.5t^2 for this ramp (D = 2 s)
        self.assertLess(best(1.0, 1.0), best(1.0, 1.5))

    def test_h_keyframes_move_the_picture(self):
        keys = lambda *v: [{'t': t, 'v': x, 'ease': 'ease-in-out'} for t, x in v]
        job, tl = self.project([('a.mp4', 0, 1.5, {'keyframes': {
            'scale': keys((0, 1.0), (1.4, 2.0)), 'x': keys((0, -0.3), (1.4, 0.3)), 'y': keys((0, 0), (1.4, 0.1)),
            'rotate': keys((0, 0), (1.4, 12)), 'opacity': keys((0, 0.0), (0.5, 1.0))}})],
            ops=[{'op': 'add_overlay', 'file': 'wide.mp4', 'in': 0, 'out': 1.5, 'start': 0, 'layout': 'pip-tr'}])
        o = tl['tracks']['overlay'][0]['id']
        for prop, k in (('x', keys((0, 0), (1.4, -0.3))), ('opacity', keys((0, 1), (1.4, 0.4))), ('scale', keys((0, 1), (1.4, 1.5)))):
            T.apply_op(job, {'op': 'set_keyframes', 'id': o, 'prop': prop, 'keys': k}, USER)
        result = render.render_timeline(job, _size=SMALL)
        out = e.OUTPUT / result['output']
        self.assertLess(sum(pixels(out, at=0.0)) / 1024, sum(pixels(out, at=0.7)) / 1024)  # faded in from black
        self.assertGreater(diff(pixels(out, at=0.6), pixels(out, at=1.4)), 8)
        # smooth motion: consecutive frames of a slow push differ, but never jump
        job, _ = self.project([('a.mp4', 0, 1, {'keyframes': {'scale': keys((0, 1.0), (1, 1.2))}})])
        self.assertTrue(render.render_timeline(job, _size=SMALL)['qa']['pass'])
        # the maximum of 32 keys per property still parses
        many = keys(*[(i * 0.03, 1 + (i % 2) * 0.1) for i in range(32)])
        job, tl = self.project([('a.mp4', 0, 1, {'keyframes': {'scale': many, 'opacity': keys(*[(i * 0.03, (i % 2) * 0.5 + 0.5) for i in range(32)]),
                                                     'x': keys(*[(i * 0.03, (i % 2) * 0.1) for i in range(32)])}})])
        ctx = render._Ctx(job, tl, 'preview', 'cpu', None, SMALL)
        self.assertTrue(render._build_segments(ctx, [0], emit=False)[0].is_file())

    def test_i_split_with_keyframes_and_ramp(self):
        keys = [{'t': 0, 'v': 1.0, 'ease': 'linear'}, {'t': 1.8, 'v': 1.5, 'ease': 'linear'}]
        job, tl = self.project([('a.mp4', 0, 4, {'keyframes': {'scale': keys}})])
        tl, _ = T.apply_op(job, {'op': 'split_clip', 'id': tl['tracks']['video'][0]['id'], 'at': 1.0}, USER)
        self.assertEqual(len(tl['tracks']['video'][0]['keyframes']['scale']), 1)
        job, tl = self.project([('a.mp4', 0, 3, {'ramp': {'from': 0.5, 'to': 2.5}})])
        tl, _ = T.apply_op(job, {'op': 'split_clip', 'id': tl['tracks']['video'][0]['id'], 'at': 1.0}, USER)
        self.assertAlmostEqual(tl['tracks']['video'][0]['out'], 1.0, delta=0.01)

    def test_l_rotated_phone_footage_keeps_its_shape(self):
        ff('-display_rotation', '90', '-i', e.INPUT / 'wide.mp4', '-c', 'copy', e.INPUT / 'rotated.mp4')
        self.assertEqual(render._display_size(e.INPUT / 'rotated.mp4'), (1080, 1920))

    def test_j_cancel(self):
        job, _ = self.project([('wide.mp4', 0, 5, {'effect': 'light-leak-warm'}), ('tall.mp4', 0, 5)])
        event = threading.Event()
        event.set()
        with self.assertRaises(render.Cancelled):
            render.render_timeline(job, cancel_event=event)
        event = threading.Event()
        timer = threading.Timer(0.8, event.set)
        timer.start()
        with self.assertRaises(render.Cancelled):
            render.render_timeline(job, 'full', cancel_event=event)
        timer.cancel()
        self.assertFalse((e.OUTPUT / f'{job}.mp4').exists())
        self.assertFalse(list(e.OUTPUT.glob('.*')))
        self.assertFalse(list((e.PROJECTS / job).glob('work-*')))
        self.assertFalse(list((e.PROJECTS / job / 'segments').glob('.*')))

    def test_k_other_formats_and_empty_video_track(self):
        for fmt, size in (('16:9', (960, 540)), ('1:1', (540, 540)), ('4:5', (540, 674))):
            job, _ = self.project([('a.mp4', 0, 1)], fmt=fmt)
            result = render.render_timeline(job)
            self.assertEqual(probe(e.OUTPUT / result['output'])[:2], size)
        job, _ = self.project([], ops=[{'op': 'add_text', 'text': 'Only a title', 'start': 0, 'duration': 1}])
        result = render.render_timeline(job, _size=SMALL)
        self.assertAlmostEqual(probe(e.OUTPUT / result['output'])[2], 1.0, delta=0.15)


if __name__ == '__main__':
    unittest.main()
