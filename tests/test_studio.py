import unittest,tempfile,subprocess,shutil,contextlib,json
from pathlib import Path
from unittest.mock import patch
from studio import engine as e
from studio.catalog import STYLES
class StudioTest(unittest.TestCase):
    def test_catalog_and_skills(self):
        self.assertEqual(len(STYLES),58)
        for style in STYLES:
            self.assertTrue((e.ROOT/'.claude/skills'/('style-'+style)/'SKILL.md').exists())
    def test_unsafe_paths(self):
        for path in ('../video.mp4','/etc/passwd','x\\y.mp4','-x.mp4'):
            with self.assertRaises(ValueError):e.safe_name(path)
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_real_assembly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);inp=root/'input';out=root/'output';proj=root/'projects'
            for p in (inp,out,proj):p.mkdir()
            subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','lavfi','-i','testsrc2=size=320x240:rate=30','-t','1.2','-c:v','libx264','-pix_fmt','yuv420p',str(inp/'test.mp4')],check=True)
            with patch.multiple(e,INPUT=inp,OUTPUT=out,PROJECTS=proj):
                plan=e.auto_plan('saas-demo',['test.mp4'],1,'Studio test')
                plan['clips'][0]['captions']=[{'start':0.1,'end':0.8,'text':'Verified subtitle'}]
                result=e.render('123456abcdef',plan,'preview')
                meta=e.probe(result);self.assertEqual((meta['width'],meta['height']),(540,960));self.assertTrue(meta['audio']);self.assertTrue((out/'123456abcdef.jpg').exists())
                events=[json.loads(x) for x in (proj/'123456abcdef/events.jsonl').read_text().splitlines()]
                self.assertEqual(events[-1]['action'],'complete')
                plan['clips'][0]['duration']=40
                with self.assertRaises(ValueError):e.verify_plan(plan)
if __name__=='__main__':unittest.main()
