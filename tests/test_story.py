"""Story mode, brief titles, hashtags, credit line, true peak and the frame tools."""
import base64
import json
import os
import re
import unittest
from unittest.mock import patch

from studio import autoedit, frames, jobs, social, story, timeline, worker
from studio import engine as e
from tests.test_automation import Base, ffmpeg
from tests.test_interactive import Base as CloneBase, Client

BRIEF = ('Instagram uchun 30 soniyali reel. Matn:\n"Bu quyon hech kimga tegmasdi…"\n"…lekin ular uni xafa qilishdi"\n'
         '"Endi navbat quyonda 😏"\n"Oxirini kuting!"\nBig Buck Bunny (c) Blender Foundation, CC-BY.')
LINES = ['Bu quyon hech kimga tegmasdi…', '…lekin ular uni xafa qilishdi', 'Endi navbat quyonda 😏', 'Oxirini kuting!']
COLOURS = ('maroon', 'white', 'blue', 'yellow', 'green', 'pink', 'navy', 'orange')


def scene_film(path, scenes=16, seconds=5, audio=None):
    """A film of ``scenes`` moving test cards, each with its own tint, so scene changes are real."""
    args, graph = [], []
    for i in range(scenes):
        args += ['-f', 'lavfi', '-i', f'testsrc2=size=320x180:rate=30:duration={seconds}']
        graph.append(f'[{i}:v]hue=h={i * 137 % 360},drawbox=x=0:y=0:w=iw:h=ih:color={COLOURS[i % 8]}@0.9:t=fill[v{i}]')
    graph.append(''.join(f'[v{i}]' for i in range(scenes)) + f'concat=n={scenes}:v=1:a=0[v]')
    extra = ['-map', f'{scenes}:a', '-c:a', 'aac', '-shortest'] if audio else []
    if audio:
        args += ['-f', 'lavfi', '-i', audio]
    ffmpeg(*args, '-filter_complex', ';'.join(graph), '-map', '[v]', *extra, '-c:v', 'libx264', '-preset', 'ultrafast',
           '-pix_fmt', 'yuv420p', path)


class TextTest(unittest.TestCase):
    def test_title_lines(self):
        self.assertEqual(story.title_lines(BRIEF), LINES)
        self.assertEqual(story.title_lines('Text:\nFirst line\n- Second line\n\nnot a title'), ['First line', 'Second line'])
        self.assertEqual(story.title_lines('Make a reel.\n"Alpha"\n«Бета»'), ['Alpha', 'Бета'])
        self.assertEqual(story.title_lines('Titles: "One" "Two"'), ['One', 'Two'])
        self.assertEqual(story.title_lines('A reel about the "quiet" bunny, context: none'), [])

    def test_brief_hook_is_never_an_instruction(self):
        self.assertEqual(story.brief_hook('The bunny strikes back. Make it fast.')[0], 'The bunny strikes back')
        for brief in ('Instagram uchun 30 soniyali reel. Matn:', 'Assemble this for Instagram', 'trend',
                      'Big Buck Bunny (c) Blender Foundation', ''):
            title, why = story.brief_hook(brief)
            self.assertEqual(title, '', brief)
            self.assertTrue(why)

    def test_undrawable_symbols_are_removed(self):
        with patch.object(story, '_drawable', lambda ch: False):
            self.assertEqual(story.drawable_text('Endi navbat quyonda 😏'), ('Endi navbat quyonda', '😏'))
        self.assertEqual(story.drawable_text('Oddiy matn…'), ('Oddiy matn…', ''))

    def test_hashtags_are_not_brief_words(self):
        brief = ('Instagram uchun 30 soniyali trend reel: kuchli hook birinchi 2 soniyada, tez kesimlar, eng kulgili va '
                 'harakatli lahzalar. Big Buck Bunny (c) Blender Foundation, CC-BY.')
        tags = social._hashtags(brief, '', {'format': '9:16', 'style': 'fast-cut-reel'})
        self.assertEqual(tags, ['#reels', '#animation', '#shortfilm', '#bunny'])
        self.assertEqual(social._hashtags(BRIEF, '', {'format': '9:16'}), ['#reels', '#animation', '#shortfilm', '#bunny'])
        self.assertEqual(social._hashtags('сделай ролик: первые секунды, сильный монтаж', '', {'format': '16:9'}), ['#video'])

    def test_credit_line(self):
        self.assertEqual(social.credit_line(BRIEF), 'Video: Big Buck Bunny © Blender Foundation, CC BY')
        self.assertEqual(social.credit_line('', 'Music: X © Y, CC-BY 3.0'), 'Music: X © Y, CC BY 3.0')
        self.assertEqual(social.credit_line('A list: (a) one'), '')

    def test_pace_and_title_placement(self):
        self.assertEqual([story.cut_pace(None, s) for s in (1.8, 3.5, 6)], ['fast', 'balanced', 'calm'])
        self.assertEqual(story.cut_pace('calm', 1.0), 'calm')
        clips = [(0, 2, 'climax'), (2, 8, 'setup'), (8, 14, 'conflict'), (14, 22, 'climax'), (22, 30, 'resolution')]
        placed = story.place_titles(LINES, clips)
        self.assertEqual([p[1] for p in placed], [0.0, 8, 14, 22])
        two = story.place_titles(LINES[:2], clips)
        self.assertEqual([p[1] for p in two], [0.0, 14])


class StoryTest(Base):
    def setUp(self):
        super().setUp()
        scene_film(self.inp / 'film.mp4')

    def build(self, job, **kw):
        kw = {'style': 'fast-cut-reel', 'target': 30, 'transcripts': {}, 'cut_pace': 'fast', **kw}
        return autoedit.assemble(job, ['film.mp4'], **kw), timeline.load(job)

    def test_order_lengths_margins_and_titles(self):
        report, tl = self.build('aaaaaaaaaaaa', brief=BRIEF)
        self.assertEqual(report['selection'], 'story')
        clips = tl['tracks']['video']
        self.assertTrue(14 <= len(clips) <= 19, len(clips))
        self.assertAlmostEqual(timeline.duration(tl), 30, delta=0.51)
        hook = report['story']['hook']
        self.assertTrue(hook['flash_forward'])
        self.assertEqual([hook['source'][0]], [clips[0]['in']])
        body = [c['in'] for c in clips[1:]]
        self.assertEqual(body, sorted(body))
        self.assertTrue(all(c['speed'] == 1.0 for c in clips))
        self.assertLessEqual(sum(bool(c['ramp']) for c in clips), 2)
        # 16:9 into 9:16 is cropped full-bleed around the subject, titles low in the safe area
        self.assertEqual({c['fit'] for c in clips}, {'fill'})
        self.assertEqual({t['position'] for t in tl['tracks']['text']}, {'lower'})
        self.assertEqual({t['preset'] for t in tl['tracks']['text']}, {'kinetic-slam'})
        layout = timeline.video_layout(tl)
        for a, b in layout:                     # every cut sits on the 120 BPM grid
            self.assertAlmostEqual(a * 2, round(a * 2), delta=0.01)
            self.assertTrue(1.0 - 0.01 <= b - a <= 2.5 + 0.01, (a, b))
        design = tl['audio_master']['design']
        self.assertEqual((design['bpm'], design['bed'], design['hits']), (120, True, True))
        self.assertTrue(design['whoosh'])
        self.assertEqual(design['riser'], tl['tracks']['text'][-1]['start'])
        self.assertTrue(all(m['motion'] for m in report['story']['motion']))
        from studio import analysis
        cuts = [0.0, *analysis.analyze('film.mp4')['scenes'], 80.0]
        for c in clips:
            self.assertFalse(any(c['in'] + 0.001 < s < c['out'] - 0.001 for s in cuts), c)
            for edge in (c['in'], c['out']):
                near = min(abs(edge - s) for s in cuts)
                self.assertTrue(near <= 0.051 or near >= 0.399, (edge, near))
        self.assertEqual([a['name'] for a in report['story']['acts']], ['setup', 'conflict', 'climax', 'resolution'])
        self.assertTrue(all(a['shots'] >= 1 for a in report['story']['acts']))
        text = tl['tracks']['text']
        self.assertEqual([t['text'] for t in text], LINES)
        starts = [a for a, _ in timeline.video_layout(tl)]
        for item in text:
            self.assertTrue(any(abs(item['start'] - s) < 0.002 for s in starts), item)
        for a, b in zip(text, text[1:]):
            self.assertLessEqual(a['start'] + a['duration'], b['start'])
        self.assertTrue(all(u['reasons'] for u in report['units'] if u['status'] == 'chosen'))
        data = social.package_copy(tl, brief=BRIEF)
        self.assertTrue(data['post_caption'].startswith(LINES[0]))
        self.assertIn('Video: Big Buck Bunny © Blender Foundation, CC BY', data['post_caption'])

    def test_no_usable_title_adds_no_text_and_calm_is_longer(self):
        report, tl = self.build('bbbbbbbbbbbb', brief='Assemble this for Instagram', cut_pace='calm')
        self.assertEqual(tl['tracks']['text'], [])
        self.assertTrue(any(x.startswith('No on-screen text added') for x in report['limitations']))
        clips = tl['tracks']['video']
        self.assertLess(len(clips), 8)
        self.assertGreater(sum(c['out'] - c['in'] for c in clips) / len(clips), 3.4)
        design = tl['audio_master']['design']
        self.assertEqual((design['bpm'], design['hits'], design['riser']), (90, False, None))
        self.assertFalse(any(c['ramp'] for c in clips))

    def test_frame_tools(self):
        sheet = frames.frames('film.mp4', 10, 20, 5, 1000)
        self.assertEqual((sheet['times'], sheet['cell'][0]), ([11.0, 13.0, 15.0, 17.0, 19.0], 320))
        self.assertEqual(sheet['path'].read_bytes()[:2], b'\xff\xd8')
        self.assertEqual(sheet['path'].parent, e.CACHE)
        scenes = frames.scene_frames('film.mp4')
        self.assertEqual(len(scenes['times']), 16)
        with patch.object(frames, 'MAX_SCENES', 4):
            few = frames.scene_frames('film.mp4')
        self.assertEqual((len(few['times']), few['total_scenes']), (4, 16))
        with self.assertRaises(ValueError):
            frames.frames('film.mp4', 30, 10)


class TruePeakTest(Base):
    def test_loud_input_is_delivered_under_minus_one_dbtp(self):
        # Full-scale square wave plus noise: the worst case for lossy encoding overshoot.
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=30:duration=6', '-f', 'lavfi', '-i',
               "aevalsrc='0.99*(2*gt(sin(2*PI*997*t),0)-1)*gt(mod(t,1),0.5)+0.05*(random(0)-0.5)':s=48000:d=6",
               '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'pcm_s16le', self.inp / 'loud.mov')
        job = jobs.create({'mode': 'auto', 'files': ['loud.mov'], 'brief': '', 'style': 'fast-cut-reel', 'format': '9:16',
                           'duration': 5, 'language': 'auto', 'quality': 'preview', 'transcribe': False, 'pace': 'fast'})
        self.assertEqual(worker.main(job), 0)
        report = json.loads((self.out / f'{job}.qa.json').read_text())
        self.assertLessEqual(report['true_peak'], -1.0, report)
        self.assertTrue(report['pass'], report)


class FrameToolStdioTest(CloneBase):
    def test_get_render_frames_over_stdio(self):
        c = Client(self.root)
        self.addCleanup(c.close)
        c.rpc('initialize', {'protocolVersion': '2025-06-18'})
        tool = next(t for t in c.rpc('tools/list')['tools'] if t['name'] == 'get_render_frames')
        self.assertNotIn('file', tool['inputSchema']['properties'])
        err, message = c.call('get_render_frames')
        self.assertTrue(err)
        self.assertIn('No project is open', message)
        err, project = c.call('create_project', {'format': '9:16'})
        self.assertFalse(err, project)
        job, out = project['job'], self.root / 'output'
        err, message = c.call('get_render_frames')
        self.assertTrue(err)
        self.assertIn('No rendered output', message)
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=180x320:rate=30:duration=4', '-c:v', 'libx264', '-preset', 'ultrafast',
               '-pix_fmt', 'yuv420p', out / f'{job}.preview.mp4')
        (out / f'{job}.qa.json').write_text(json.dumps({'file': f'{job}.preview.mp4', 'pass': False, 'lufs': -20.0, 'checks': {
            'loudness': {'pass': False, 'warning': False}, 'freeze': {'pass': False, 'warning': True}}}))

        def look(args):
            r = c.rpc('tools/call', {'name': 'get_render_frames', 'arguments': args})
            self.assertFalse(r['isError'], r)
            image, text = r['content']
            self.assertEqual((image['type'], image['mimeType']), ('image', 'image/jpeg'))
            self.assertEqual(base64.b64decode(image['data'])[:2], b'\xff\xd8')
            return json.loads(text['text'])

        info = look({'count': 4, 'width': 160})
        self.assertEqual((info['render'], info['times'], info['columns']), ('preview', [0.5, 1.5, 2.5, 3.5], 4))
        self.assertEqual((info['qa']['failed'], info['qa']['warnings'], info['qa']['lufs']), (['loudness'], ['freeze'], -20.0))
        self.assertFalse(info['timeline_changed_since_render'])
        self.assertEqual(look({'count': 3, 'start': 0, 'end': 1.5})['times'], [0.25, 0.75, 1.25])
        self.assertFalse(c.call('set_meta', {'cta': 'Go'})[0])
        os.utime(out / f'{job}.preview.mp4', (1, 1))
        self.assertTrue(look({})['timeline_changed_since_render'])
        for args in ({'which': 'full'}, {'which': '../x'}, {'count': 17}, {'width': 640}, {'path': '/etc/passwd'},
                     {'file': 'v.mp4'}, {'start': 3, 'end': 1}):
            r = c.rpc('tools/call', {'name': 'get_render_frames', 'arguments': args})
            self.assertTrue(r['isError'], args)
            self.assertNotIn(str(self.root), r['content'][0]['text'])
        # burned-in captions are transcript text: no frames without consent
        (out / f'{job}.srt').write_text('1')
        err, message = c.call('get_render_frames')
        self.assertTrue(err)
        self.assertIn('consent', message)

    def test_get_frames_over_stdio(self):
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=30:duration=4', '-c:v', 'libx264', '-preset', 'ultrafast',
               '-pix_fmt', 'yuv420p', self.root / 'input' / 'v.mp4')
        c = Client(self.root)
        self.addCleanup(c.close)
        c.rpc('initialize', {'protocolVersion': '2025-06-18'})
        self.assertLessEqual({'get_frames', 'get_scene_frames'}, {t['name'] for t in c.rpc('tools/list')['tools']})
        for name, args, count in (('get_frames', {'file': 'v.mp4', 'count': 4, 'width': 160}, 4),
                                  ('get_scene_frames', {'file': 'v.mp4'}, 1)):
            r = c.rpc('tools/call', {'name': name, 'arguments': args})
            self.assertFalse(r['isError'], r)
            image, text = r['content']
            self.assertEqual((image['type'], image['mimeType']), ('image', 'image/jpeg'))
            self.assertEqual(base64.b64decode(image['data'])[:2], b'\xff\xd8')
            self.assertEqual(len(json.loads(text['text'])['times']), count)
        for args in ({'file': '../v.mp4'}, {'file': '/etc/passwd'}, {'file': 'v.mp4', 'count': 40},
                     {'file': 'v.mp4', 'path': 'x'}):
            r = c.rpc('tools/call', {'name': 'get_frames', 'arguments': args})
            self.assertTrue(r['isError'], args)
            self.assertNotIn(str(self.root), r['content'][0]['text'])


if __name__ == '__main__':
    unittest.main()
