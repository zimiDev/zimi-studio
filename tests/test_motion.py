"""Motion mode: planner, spec validation, real short renders, MCP tool and the worker."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import engine as e
from studio import jobs, mcp_server, motion, server, timeline, worker

HAS_FFMPEG = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))
LINES = ['2026 tugadi.', 'Rejalar tayyormi?', '2026 → 2027', 'Yangi imkoniyatlar!', 'Yangi yilingiz muborak!']
CTA = "Obuna bo'ling va izohga 2027 deb yozing"


def probe(path):
    return json.loads(subprocess.run(['ffprobe', '-v', 'error', '-count_frames', '-show_streams', '-show_format', '-of',
                                      'json', str(path)], check=True, capture_output=True, text=True).stdout)


class PlanTest(unittest.TestCase):
    def test_kinds_colours_and_determinism(self):
        scenes = motion.plan_scenes(LINES, CTA)
        self.assertEqual([s['kind'] for s in scenes], ['slam', 'slam', 'count', 'burst', 'burst', 'cta'])
        self.assertEqual(scenes, motion.plan_scenes(LINES, CTA))
        self.assertTrue(all(a['bg'] != b['bg'] for a, b in zip(scenes, scenes[1:])))
        self.assertEqual([s['duration'] for s in scenes], [2.2] * 5 + [3.3])
        self.assertEqual(motion.plan_scenes(['Hi', '2027 yil'])[1]['kind'], 'count')
        self.assertEqual(motion.plan_scenes(['Hi', '10 ta yangi reja'])[1]['kind'], 'slam')

    def test_images_are_all_used(self):
        scenes = motion.plan_scenes(['a', 'b'], images=['x.png', 'y.png', 'z.png'])
        self.assertEqual(sorted(s['image'] for s in scenes if s['kind'] == 'image'), ['x.png', 'y.png', 'z.png'])
        self.assertEqual(scenes[0]['kind'], 'slam')

    def test_custom_palette_keeps_text_legible(self):
        for s in motion.plan_scenes(['a', 'b', 'c'], palette={'bg': '#101010', 'ink': '#141414', 'accent': '#181818'}):
            self.assertGreaterEqual(motion._contrast(s['bg'], s['ink']), 3)


class SpecTest(unittest.TestCase):
    def test_defaults_and_brief(self):
        spec = motion.validate_spec({'brief': 'Birinchi gap. Ikkinchi gap!\nUchinchi'})
        self.assertEqual(spec['lines'], ['Birinchi gap.', 'Ikkinchi gap!', 'Uchinchi'])
        self.assertEqual((spec['format'], spec['palette'], spec['beat'], spec['music']), ('9:16', 'red', 2.2, None))

    def test_rejections(self):
        ok = {'lines': ['a']}
        for bad in ({}, {'lines': []}, {'lines': 'a'}, {'lines': ['a'] * 15}, {'lines': ['x' * 91]}, {'lines': ['  ']},
                    {**ok, 'cta': 'x' * 61}, {**ok, 'language': 'de'}, {**ok, 'format': '2:1'}, {**ok, 'beat': 1.0},
                    {**ok, 'beat': float('nan')}, {**ok, 'beat': True}, {**ok, 'palette': 'blue'},
                    {**ok, 'palette': {'bg': 'red', 'ink': '#000000', 'accent': '#FFFFFF'}}, {**ok, 'images': ['../a.png']},
                    {**ok, 'music': 'missing.mp3'}, {**ok, 'quality': 'x'}, {**ok, 'path': '/x'}):
            with self.assertRaises(ValueError, msg=str(bad)[:60]):
                motion.validate_spec(bad)

    def test_sound_field(self):
        self.assertEqual(motion.validate_spec({'lines': ['a']})['sound'], 'sfx')
        with self.assertRaises(ValueError):
            motion.validate_spec({'lines': ['a'], 'sound': 'music'})

    def test_type_fits_inside_the_circle(self):
        for text in ('2026 TUGADI.', 'REJALAR TAYYORMI?', 'YANGI IMKONIYATLAR!'):
            size, lines = motion._fit_circle(text, 464, 324, 75)
            self.assertEqual(' '.join(lines), text)
            self.assertTrue(all(motion._width(x, size) <= 2 * 464 * 0.92 for x in lines))

    def test_http_request_shape(self):
        request = server.validate_motion({'lines': ['a'], 'quality': 'full'})
        self.assertEqual((request['mode'], request['quality'], request['style'], request['files']),
                         ('motion', 'full', 'poster-motion', []))
        with self.assertRaises(server.ApiError):
            server.validate_motion({'lines': ['a'], 'beat': 99})


@unittest.skipUnless(HAS_FFMPEG, 'FFmpeg required')
class RenderTest(unittest.TestCase):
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

    def check(self, path, size, seconds):
        data = probe(path)
        video = next(s for s in data['streams'] if s['codec_type'] == 'video')
        audio = next(s for s in data['streams'] if s['codec_type'] == 'audio')
        self.assertEqual((video['width'], video['height'], video['r_frame_rate']), (*size, '30/1'))
        self.assertEqual(int(video['nb_read_frames']), round(seconds * 30))
        self.assertEqual((audio['codec_name'], audio['sample_rate']), ('aac', '48000'))
        self.assertAlmostEqual(float(data['format']['duration']), seconds, delta=0.05)

    def test_two_scenes_small_with_image(self):
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=blue:s=120x160', '-frames:v', '1',
                        str(self.inp / 'cut.png')], check=True)
        scenes = motion.plan_scenes(["O'zbek {tili}", 'Rasm'], images=['cut.png'], beat=1.2)
        self.assertEqual([s['kind'] for s in scenes], ['slam', 'image'])
        for i, scene in enumerate(scenes):
            out = motion.render_scene(scene, '9:16', self.inp / f's{i}.mp4', size=(270, 480))
            self.check(out, (270, 480), 1.2)

    def test_effects_are_audible_and_optional(self):
        def peak(path):
            text = subprocess.run(['ffmpeg', '-hide_banner', '-i', str(path), '-af', 'volumedetect', '-f', 'null', '-'],
                                  capture_output=True, text=True).stderr
            return float(re.search(r'max_volume: (-?[\d.]+) dB', text)[1])
        for sound, audible in (('sfx+bed', True), ('none', False)):
            scene = motion.plan_scenes(['2027 yil', 'Ha!'], beat=1.2, sound=sound)[0]
            out = motion.render_scene(scene, '9:16', self.inp / f'{audible}.mp4', size=(270, 480))
            self.assertEqual(peak(out) > -20, audible)
            self.assertLess(peak(out), 0.01)

    def test_mcp_tool_builds_with_claude_actor(self):
        job = 'abcdefabcdef'
        srv = mcp_server.Server(job, {'ZIMI_FILES': '["other.mp4"]'})
        result = srv.call('generate_motion_scenes', {'lines': ['Salom'], 'beat': 1.2, 'format': '1:1'})
        self.assertFalse(result['isError'], result)
        item = timeline.load(job)['tracks']['video'][0]
        self.assertEqual(item['origin'], 'claude')
        self.assertFalse(srv.call('add_clip', {'file': item['file'], 'in': 0, 'out': 1})['isError'])
        self.assertTrue(srv.call('generate_motion_scenes', {'lines': ['a'], 'beat': 9})['isError'])

    def test_refuses_to_replace_footage(self):
        job = 'cccccccccccc'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=160x90:rate=30:duration=1',
                        '-pix_fmt', 'yuv420p', str(self.inp / 'real.mp4')], check=True)
        timeline.create(job, timeline.empty(job), {'origin': 'user'})
        timeline.apply_op(job, {'op': 'add_clip', 'file': 'real.mp4', 'in': 0, 'out': 1}, {'origin': 'user'})
        with self.assertRaises(ValueError):
            motion.build(job, {'lines': ['a']}, {'origin': 'claude'})

    def test_worker_end_to_end(self):
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=330:duration=5',
                        str(self.inp / 'beat.wav')], check=True)
        request = server.validate_motion({'lines': ['Yangi yil!', '2026 → 2027'], 'cta': "Obuna bo'ling",
                                          'beat': 1.2, 'music': 'beat.wav'})
        job = jobs.create(request)
        self.assertEqual(worker.main(job), 0, jobs.state(job))
        self.assertEqual(jobs.state(job)['status'], 'done')
        tl = timeline.load(job)
        self.assertEqual((tl['style'], len(tl['tracks']['video']), len(tl['tracks']['text']), len(tl['tracks']['audio'])),
                         ('poster-motion', 3, 0, 1))
        self.assertEqual((tl['meta']['cta'], tl['meta']['cover_text']), ("Obuna bo'ling", ''))
        self.assertIn("Obuna bo'ling", tl['meta']['post_caption'])
        self.check(self.out / f'{job}.preview.mp4', (540, 960), 4.2)
        qa = json.loads((self.out / f'{job}.qa.json').read_text())
        self.assertTrue(qa['pass'] and qa['checks']['loudness']['pass'], qa['checks'])
        rows = [json.loads(x) for x in (self.proj / job / 'events.jsonl').read_text().splitlines()]
        scenes = [r for r in rows if r['action'] == 'motion.scene']
        self.assertEqual((len(scenes), {r['origin'] for r in scenes}), (3, {'stage'}))
        self.assertNotIn('claude', {r.get('origin') for r in rows})


if __name__ == '__main__':
    unittest.main()
