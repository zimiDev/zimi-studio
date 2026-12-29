import hashlib, subprocess, sys, tempfile, collections, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import engine as e, render as R, timeline as T
tmp = Path(tempfile.mkdtemp()); e.INPUT, e.PROJECTS, e.OUTPUT = tmp/'i', tmp/'p', tmp/'o'
for d in (e.INPUT, e.PROJECTS, e.OUTPUT): d.mkdir()
subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=400x700:r=30:d=3','-vf',"crop=270:480:x='60+14*sin(n*0.9)+6*sin(n*2.1)':y='100+12*cos(n*1.1)'",str(e.INPUT/'s.mp4')],check=True)
print(subprocess.run(['ffmpeg','-version'],capture_output=True,text=True).stdout.split('\n')[0])
J='a'*12; T.create(J,T.empty(J),{'origin':'user'}); _,ev=T.apply_op(J,{'op':'add_clip','file':'s.mp4','in':0,'out':3}); T.apply_op(J,{'op':'set_stabilize','id':ev['target'],'strength':.8})
real=R._ffmpeg; log=[]
def spy(args,*a,**k):
    args=[str(x) for x in args]; det=any('vidstabdetect' in x for x in args)
    if not det:
        args=mode(args,k)
    out=real(args,*a,**k)
    if det:
        d=(Path(k['cwd'])/'shake.trf').read_bytes(); log.append(hashlib.md5(d).hexdigest()[:6]+f'/{len(d)}')
    return out
R._ffmpeg=spy
def script(args): return Path(args[args.index(next(x for x in args if 'filter_complex' in x))+1])
def edit(f):
    def m(args,k):
        p=script(args); s=p.read_text(); n=f(s); assert n!=s; p.write_text(n); return args
    return m
modes={'app':lambda a,k:a,'fc_threads1':lambda a,k:['-filter_complex_threads','1',*a],'no unsharp':edit(lambda s:s.replace(',unsharp=5:5:0.4:3:3:0','')),
 'format first':edit(lambda s:s.replace('[0:v]vidstab','[0:v]format=yuv420p,vidstab')),'copy first':edit(lambda s:s.replace('[0:v]vidstab','[0:v]copy,vidstab')),'dec threads1':lambda a,k:['-threads','1',*a]}
for name,mode in modes.items():
    ctx=R._Ctx(J,T.load(J),'preview','cpu',None,(270,480)); outs=collections.Counter(); log.clear()
    for i in range(20):
        o=tmp/f'x{i}.mp4'; R._render_segment(ctx,ctx.items[0],ctx.frames[0],o,2)
        outs[subprocess.run(['ffmpeg','-v','error','-i',str(o),'-map','0:v','-f','md5','-'],capture_output=True,text=True).stdout[4:10]]+=1
    print(f'{name:14} trf={dict(collections.Counter(log))} out={sorted(outs.values(),reverse=True)}',flush=True)
