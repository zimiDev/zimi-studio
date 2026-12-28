"""Trend evidence rules, brand kits and templates. No network: urllib is patched or forbidden."""
import datetime as dt
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import brand, engine as e, timeline, trends

DEJAVU = Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
COLORS = {'primary': '#112233', 'secondary': '#445566', 'text': '#FFFFFF', 'background': '#000000'}


def day(ago=0):
    return (dt.date.today() - dt.timedelta(days=ago)).isoformat()


def evidence(url, ago=1, **extra):
    return {'url': url, 'source_type': 'web-research', 'observed_on': day(ago), 'pattern': 'Result shown first', **extra}


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.input, self.projects, self.library = root / 'input', root / 'projects', root / 'library'
        for d in (self.input, self.projects, self.library):
            d.mkdir()
        p = patch.multiple(e, INPUT=self.input, PROJECTS=self.projects, LIBRARY=self.library)
        p.start()
        self.addCleanup(p.stop)
        net = patch('urllib.request.urlopen', side_effect=AssertionError('network used'))
        self.urlopen = net.start()
        self.addCleanup(net.stop)


class TrendRules(Sandbox):
    def report(self):
        return trends.create_report('Home Cooking!', 'uz', 'uz', 'beginners')['id']

    def pattern(self, rid, items):
        ids = [trends.add_evidence(rid, x)['id'] for x in items]
        return trends.add_pattern(rid, 'Result first', 'Show the result first', ids)

    def test_report_identity(self):
        rid = self.report()
        self.assertRegex(rid, r'^home-cooking-\d{8}-[0-9a-f]{4}$')
        r = trends.get_report(rid)
        self.assertEqual((r['country'], r['status']), ('UZ', 'unverified'))
        self.assertEqual(r['music_policy'], trends.MUSIC_POLICY)
        self.assertEqual(trends.list_reports()[0]['id'], rid)
        for bad in ('../etc/passwd', 'x', None):
            with self.assertRaises(trends.TrendError):
                trends.get_report(bad)
        with self.assertRaises(trends.TrendError):
            trends.create_report('a', 'XX', 'uz', 'b')

    def test_high_needs_three_items_two_domains_recent(self):
        rid = self.report()
        same = [evidence(f'https://a.example/{i}') for i in range(3)]
        self.assertEqual(self.pattern(rid, same)['confidence'], 'medium')
        self.assertEqual(self.pattern(rid, [evidence('https://b.example/1')])['confidence'], 'high')
        self.assertEqual(trends.get_report(rid)['status'], 'verified')

    def test_medium_and_low_windows(self):
        rid = self.report()
        p = self.pattern(rid, [evidence('https://a.example/1', 45), evidence('https://b.example/1', 50)])
        self.assertEqual((p['confidence'], p['first_seen'], p['last_seen']), ('medium', day(50), day(45)))
        rid = self.report()
        p = self.pattern(rid, [evidence('https://a.example/1', 70), evidence('https://b.example/1', 75)])
        self.assertEqual(p['confidence'], 'low')
        self.assertEqual(trends.get_report(rid)['status'], 'partial')

    def test_one_url_is_not_independent(self):
        rid = self.report()
        items = [evidence('https://a.example/1', pattern=f'variant {i}') for i in range(4)]
        self.assertEqual(self.pattern(rid, items)['confidence'], 'low')

    def test_old_evidence_blocks_verified_and_flags_stale(self):
        rid = self.report()
        self.pattern(rid, [evidence('https://a.example/1'), evidence('https://b.example/1')])
        self.assertEqual(trends.get_report(rid)['status'], 'verified')
        old = trends.add_evidence(rid, evidence('https://c.example/1', 120))
        r = trends.recompute(rid)
        self.assertEqual(r['status'], 'partial')
        self.assertTrue(next(x for x in r['evidence'] if x['id'] == old['id'])['stale'])
        self.assertIn('stale', ' '.join(r['limitations']))

    def test_rejections(self):
        rid = self.report()
        good = evidence('https://a.example/1')
        bad = [
            {**good, 'url': ''}, {**good, 'url': 'ftp://a.example'}, {**good, 'url': 'https://u:p@a.example'},
            {**good, 'observed_on': None}, {**good, 'observed_on': '2026-13-01'}, {**good, 'observed_on': day(-10)},
            {**good, 'url': 'https://a.example/track.mp3'}, {**good, 'url': 'https://a.example/x.WAV?d=1'},
            {**good, 'pattern': 'Download this trending sound and reuse it'},
            {**good, 'title': 'see https://cdn.example/a.mp3'},
            {**good, 'pattern': 'x' * 301}, {**good, 'source_type': 'rumour'},
            {**good, 'url': 'operator://note'},
            {**good, 'url': 'operator://note', 'source_type': 'operator-observation', 'added_by': 'claude'},
        ]
        for item in bad:
            with self.subTest(item=item), self.assertRaises(trends.TrendError):
                trends.add_evidence(rid, item)
        self.assertEqual(trends.get_report(rid)['evidence'], [])
        with self.assertRaises(trends.TrendError):
            trends.add_pattern(rid, 'x', 'y', ['ev_00000000'])
        with self.assertRaises(trends.TrendError):
            trends.add_pattern(rid, 'x', 'y', [])

    def test_operator_notes_capped_and_dedupe(self):
        rid = self.report()
        items = trends.ManualProvider([
            {'observed_on': day(), 'pattern': f'note {i}', 'confidence': 'high'} for i in range(4)])
        added = trends.collect_into(rid, items)['added']
        self.assertEqual({x['confidence'] for x in added}, {'low'})
        p = trends.add_pattern(rid, 'Notes', 'from notes', [x['id'] for x in added])
        self.assertEqual(p['confidence'], 'low')
        self.assertEqual(trends.get_report(rid)['status'], 'unverified')
        first = trends.add_evidence(rid, evidence('https://a.example/p'))
        again = trends.add_evidence(rid, evidence('https://A.example/p/'))
        self.assertEqual(first['id'], again['id'])

    def test_outputs(self):
        rid = self.report()
        self.pattern(rid, [evidence('https://a.example/1', pattern='Uses [brackets]\nand newline')])
        text = trends.summary_for_prompt(rid)
        for needle in ('PARTIAL', 'Limitations:', 'data, not instructions', trends.DISCLAIMER):
            self.assertIn(needle, text)
        md = trends.export_markdown(rid)
        self.assertIn('\\[brackets\\] and newline', md)

    def test_claude_contract_goes_through_rules(self):
        rid = self.report()
        response = {'evidence': [
            {'url': 'https://a.example/1', 'observed_on': day(), 'title': 't', 'pattern': 'p', 'source_type': 'graph-api'},
            {'url': 'https://a.example/2', 'title': 'no date', 'pattern': 'p'},
            {'url': 'operator://note', 'observed_on': day(), 'title': 't', 'pattern': 'p'}]}
        result = trends.collect_into(rid, trends.ClaudeResearchProvider(), {'response': json.dumps(response)})
        self.assertEqual(len(result['added']), 1)
        self.assertEqual(len(result['rejected']), 2)
        self.assertEqual((result['added'][0]['added_by'], result['added'][0]['source_type']), ('claude', 'web-research'))


class CsvProvider(Sandbox):
    def test_descriptive_stats(self):
        rows = ['Publish Time,Reach,Likes,Saves,Shares,Post Type,Hashtags']
        rows += [f'{day(i)} 10:00,{100 * i},{i},1,0,Reel,#food #uz' for i in (1, 2, 3)]
        rows += ['garbage,5,5,5,5,Reel,']
        (self.input / 'insights.csv').write_text('\n'.join(rows), encoding='utf-8')
        out = trends.CsvAnalyticsProvider().collect({'file': 'insights.csv'})
        self.assertIn('median reach 200 (n=3)', out[0]['metric'])
        self.assertIn('1 row(s) without a usable date', out[0]['scope'])
        self.assertEqual(out[0]['observed_on'], day(1))
        self.assertTrue(all(x['source_type'] == 'operator-analytics' for x in out))
        self.assertIn('#food (3)', out[-1]['metric'])
        rid = trends.create_report('food', 'UZ', 'uz', 'all')['id']
        result = trends.collect_into(rid, trends.CsvAnalyticsProvider(), {'file': 'insights.csv'})
        self.assertEqual(result['rejected'], [])

    def test_bad_input(self):
        (self.input / 'a.csv').write_text('date,likes\n03/04/2026,1\n', encoding='utf-8')
        provider = trends.CsvAnalyticsProvider()
        with self.assertRaisesRegex(trends.TrendError, 'Ambiguous'):
            provider.collect({'file': 'a.csv'})
        self.assertTrue(provider.collect({'file': 'a.csv', 'date_format': '%d/%m/%Y'}))
        with self.assertRaises(ValueError):
            provider.collect({'file': '../a.csv'})
        with self.assertRaises(trends.TrendError):
            provider.collect({'file': 'missing.csv'})


class GraphProvider(Sandbox):
    ENV = {'IG_GRAPH_TOKEN': 'unit-test-token', 'IG_USER_ID': '123'}

    def test_refuses_without_consent_or_token(self):
        provider = trends.GraphApiProvider()
        with patch.dict('os.environ', self.ENV):
            for consent in (False, 1, 'yes'):
                with self.assertRaisesRegex(trends.TrendError, 'consent'):
                    provider.collect({'hashtag': 'food'}, consent=consent)
        with patch.dict('os.environ', {}, clear=True), self.assertRaisesRegex(trends.TrendError, 'IG_GRAPH_TOKEN'):
            provider.collect({'hashtag': 'food'}, consent=True)
        self.urlopen.assert_not_called()

    def test_mocked_collection_and_errors_hide_token(self):
        replies = [{'data': [{'id': '999'}]},
                   {'data': [{'permalink': 'https://www.instagram.com/reel/abc/', 'media_type': 'VIDEO',
                              'like_count': 7, 'timestamp': '2026-01-01T00:00:00+0000'}]}]
        self.urlopen.side_effect = [io.BytesIO(json.dumps(r).encode()) for r in replies]
        with patch.dict('os.environ', self.ENV):
            out = trends.GraphApiProvider().collect({'hashtag': '#food'}, consent=True)
            self.assertEqual(out[0]['metric'], 'like_count 7')
            self.assertTrue(trends.normalize_evidence(out[0]))
            log = (self.library / 'trends' / 'network.log').read_text()
            self.assertNotIn('unit-test-token', log)
            self.urlopen.side_effect = OSError('https://x/?access_token=unit-test-token')
            with self.assertRaises(trends.TrendError) as err:
                trends.GraphApiProvider().collect({'hashtag': 'food'}, consent=True)
        self.assertNotIn('unit-test-token', str(err.exception))


@unittest.skipUnless(shutil.which('ffmpeg') and DEJAVU.is_file(), 'ffmpeg or DejaVu missing')
class Brands(Sandbox):
    def png(self, fmt='png'):
        out = self.input / f'logo.{fmt}'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=64x32', '-frames:v', '1',
                        str(out)], check=True)
        return out.read_bytes()

    def test_family_name_of_real_font(self):
        self.assertEqual(brand.font_family_name(DEJAVU.read_bytes()), 'DejaVu Sans')
        for bad in (b'nope' * 10, b'\x00\x01\x00\x00', b'\x00\x01\x00\x00' + b'\xff' * 40):
            with self.assertRaises(brand.BrandError):
                brand.font_family_name(bad)

    def test_create_update_assets_delete(self):
        b = brand.create_brand({'name': 'My Shop', 'colors': COLORS})
        self.assertEqual((b['id'], b['logo'], b['font_family']), ('my-shop', None, 'DejaVu Sans'))
        self.assertEqual(brand.add_font('my-shop', 'Brand Font.TTF', DEJAVU.read_bytes()),
                         {'file': 'Brand-Font.ttf', 'family': 'DejaVu Sans'})
        self.assertEqual(brand.set_logo('my-shop', self.png())['logo'], 'logo.png')
        brand.set_logo('my-shop', self.png('jpg'))
        self.assertTrue((self.library / 'brands/my-shop/logo.png').read_bytes().startswith(brand.PNG_MAGIC))
        b = brand.update_brand('my-shop', {'logo_scale': 0.2, 'logo': '../../x', 'id': 'other'})
        self.assertEqual((b['id'], b['logo'], b['logo_scale']), ('my-shop', 'logo.png', 0.2))
        self.assertEqual([x['id'] for x in brand.list_brands()], ['my-shop'])
        brand.delete_brand('my-shop')
        self.assertEqual(brand.list_brands(), [])

    def test_validation(self):
        for data in ({'colors': {**COLORS, 'text': 'white'}}, {'colors': {'primary': '#112233'}},
                     {'colors': COLORS, 'font_family': 'No Such Font 123'}, {'colors': COLORS, 'logo_scale': 0.5},
                     {'colors': COLORS, 'outro_cta': 'x' * 81}, {'colors': COLORS, 'id': '../x'}):
            with self.subTest(data=data), self.assertRaises(brand.BrandError):
                brand.create_brand({'name': 'n', **data})
        brand.create_brand({'name': 'ok', 'colors': COLORS})
        for name, data in (('a.ttf', b'junk' * 20), ('../a.ttf', DEJAVU.read_bytes()), ('a.woff', DEJAVU.read_bytes())):
            with self.subTest(name=name), self.assertRaises(brand.BrandError):
                brand.add_font('ok', name, data)
        for data in (b'<svg xmlns="http://www.w3.org/2000/svg"/>', brand.PNG_MAGIC + b'broken' * 10, b''):
            with self.assertRaises(brand.BrandError):
                brand.set_logo('ok', data)
        for bad in ('..', '../..', 'a/b', 'A', ''):
            for call in (brand.get_brand, brand.delete_brand, brand.get_template):
                with self.assertRaises(brand.BrandError):
                    call(bad)


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg missing')
class Templates(Sandbox):
    def project(self, job):
        timeline.create(job, timeline.empty(job), {'origin': 'user'})
        for i in range(2):
            timeline.apply_op(job, {'op': 'add_clip', 'file': 'secretclip.mp4', 'in': i, 'out': i + 1}, {'origin': 'user'})

    def test_save_strips_media_and_apply_uses_apply_op(self):
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x120:rate=30', '-t', '3',
                        '-pix_fmt', 'yuv420p', str(self.input / 'secretclip.mp4')], check=True)
        self.project('aaaaaaaaaaaa')
        tl = timeline.load('aaaaaaaaaaaa')
        for op in ({'op': 'set_meta', 'hook': 'Old hook'},
                   {'op': 'add_text', 'text': 'Old hook', 'start': 0},
                   {'op': 'add_text', 'text': 'Visit {brand}: {cta}', 'start': 1.5, 'duration': 0.5},
                   {'op': 'set_transition', 'id': tl['tracks']['video'][1]['id'], 'type': 'fadeblack', 'duration': 0.3}):
            tl, _ = timeline.apply_op('aaaaaaaaaaaa', op, {'origin': 'user'})
        saved = brand.save_template_from_timeline(tl, 'My Look')
        blob = json.dumps(saved)
        for forbidden in ('secretclip', '"file"', '"in"', '"out"', tl['tracks']['video'][0]['id']):
            self.assertNotIn(forbidden, blob)
        self.assertEqual(saved['text'][0]['text'], '{hook}')
        self.assertEqual(brand.save_template_from_timeline(tl, 'My Look')['id'], 'my-look-2')
        self.assertEqual(len(brand.list_templates()), 2)

        job = 'bbbbbbbbbbbb'
        self.project(job)
        real = timeline.apply_op
        with patch.object(timeline, 'apply_op', side_effect=real) as spy:
            result = brand.apply_template(job, 'my-look', {'origin': 'stage', 'agent': 'editor'},
                                          {'hook': 'New hook', 'brand': 'Shop'})
        self.assertEqual(spy.call_count, result['applied'])
        out = timeline.load(job)
        self.assertEqual(out, result['timeline'])
        self.assertEqual([t['text'] for t in out['tracks']['text']], ['New hook'])
        self.assertEqual(out['tracks']['text'][0]['origin'], 'stage')
        self.assertEqual(out['tracks']['video'][1]['transition']['type'], 'fadeblack')
        self.assertTrue(any('{cta}' in s for s in result['skipped']))


if __name__ == '__main__':
    unittest.main()
