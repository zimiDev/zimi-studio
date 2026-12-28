import unittest,tempfile,json,subprocess,shutil,os,xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from studio import engine as e
from studio.telemetry import hook_record,append
from studio.effects import EFFECTS,TRANSITIONS
from studio.server import validate_request
class ProTests(unittest.TestCase):
 def test_hook_sanitizes(self):
    rec=hook_record({'hook_event_name':'SubagentStart','agent_id':'a123','agent_type':'motion','tool_input':{'secret':'x'}})
    self.assertEqual(rec['action'],'agent.started');self.assertEqual(rec['origin'],'claude');self.assertEqual(rec['agent_id'],'a123');self.assertNotIn('tool_input',rec)
    self.assertIsNone(hook_record({'hook_event_name':'unknown'}))
 def test_permission(self):
    with tempfile.TemporaryDirectory() as tmp:
      p=Path(tmp);(p/'foo.mp4').touch()
      with patch.object(e,'INPUT',p):
       with self.assertRaisesRegex(ValueError,'consent'):validate_request({'mode':'claude','files':['foo.mp4'],'brief':'something'})
 def test_live_effects_and_export(self):
    if not shutil.which('ffmpeg'):self.skipTest('ffmpeg missing')
    with tempfile.TemporaryDirectory() as tmp:
      root=Path(tmp);inp=root/'input';out=root/'output';proj=root/'projects'
      for p in (inp,out,proj):p.mkdir()
      subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x240:rate=30','-f','lavfi','-i','sine=frequency=220:sample_rate=48000','-t','4','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(inp/'test.mp4')],check=True)
      clips=[{'file':'test.mp4','start':0,'duration':.45,'effect':fx,'transition':TRANSITIONS[i%3],'title':'Testing' if i==0 else '', 'captions':[{'start':.05,'end':.35,'text':'Test'}] if i==0 else []} for i,fx in enumerate(EFFECTS)]
      p={'style':'cinematic-launch','format':'9:16','clips':clips,'post_caption':'Measured test'}
      with patch.multiple(e,INPUT=inp,OUTPUT=out,PROJECTS=proj):
       result=e.render('123456789abc',p,'preview');meta=e.probe(result);self.assertEqual((meta['width'],meta['height']),(540,960));self.assertTrue(meta['audio'])
       events=[json.loads(line) for line in (proj/'123456789abc/events.jsonl').read_text().splitlines()]
       self.assertTrue(any(x['action']=='render.progress' for x in events))
       self.assertTrue(any(x.get('waveform') for x in events))
       self.assertEqual(len([x for x in events if x['action']=='clip.rendered']),len(EFFECTS))
       for ext in ('mp4','jpg','json','csv','xml','srt','txt'):self.assertTrue((out/f'123456789abc.{ext}').exists())
       self.assertEqual(ET.parse(out/'123456789abc.xml').getroot().tag,'xmeml')
       self.assertEqual(events[-1]['action'],'complete')
if __name__=='__main__':unittest.main()
