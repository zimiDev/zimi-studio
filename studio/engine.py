import json, re, subprocess, time, uuid, os, math, textwrap
from pathlib import Path
from .catalog import STYLES
from .effects import EFFECTS, TRANSITIONS, DEFAULTS, filters, transition_filters
from .telemetry import append
ROOT=Path(__file__).resolve().parents[1]
INPUT=ROOT/'input'; OUTPUT=ROOT/'output'; PROJECTS=ROOT/'projects'
LIBRARY=ROOT/'library'; CACHE=PROJECTS/'.cache'
VIDEO_EXT={'.mp4','.mov','.mkv','.webm','.avi','.m4v'}
GRADES={'clean':'eq=contrast=1.02:saturation=1.02','cinematic':'eq=contrast=1.10:saturation=0.85:brightness=-0.015','warm':'eq=contrast=1.04:saturation=1.08,colorbalance=rs=0.025:bs=-0.025','cool':'eq=contrast=1.05:saturation=0.92,colorbalance=bs=0.035:rs=-0.02','vivid':'eq=contrast=1.09:saturation=1.16'}
def run(args): return subprocess.run([str(x) for x in args],check=True,capture_output=True,text=True)
def safe_name(name):
    if not isinstance(name,str) or not re.fullmatch(r'[^\W_][\w .()\-]{0,127}',name,flags=re.UNICODE) or '..' in name or '/' in name or '\\' in name: raise ValueError('Unsafe file name')
    return name
def source(name):
    p=INPUT/safe_name(name)
    if p.is_symlink() or not p.is_file() or p.suffix.lower() not in VIDEO_EXT: raise ValueError('Invalid input video: '+name)
    return p
def job_dir(job):
    if not re.fullmatch(r'[a-f0-9]{12}',job): raise ValueError('Invalid job id')
    p=PROJECTS/job
    if p.is_symlink(): raise ValueError('Invalid project')
    p.mkdir(parents=True,exist_ok=True); return p
def append_event(job,record):
    """Append one sanitized event record (dict with time/origin/agent/agent_id/action) to the job log."""
    append(job_dir(job)/'events.jsonl',record)
    return record
def event(job,agent,action,origin='stage',**data):
    """Deterministic pipeline stage event. origin='stage' is never shown as Claude activity."""
    record={'time':time.time(),'origin':origin,'agent':agent,'agent_id':'stage:'+agent,'action':action,**data}
    return append_event(job,record)
def probe(p):
    result=json.loads(run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',p]).stdout)
    v=next(s for s in result['streams'] if s['codec_type']=='video')
    duration=float(result['format']['duration'])
    if not math.isfinite(duration) or duration<=0: raise ValueError('Invalid video duration')
    return {'name':p.name,'duration':duration,'width':v['width'],'height':v['height'],'audio':any(s['codec_type']=='audio' for s in result['streams']),'codec':v.get('codec_name')}
def inspect(): return [probe(source(p.name)) for p in sorted(INPUT.iterdir()) if p.is_file() and not p.is_symlink() and p.suffix.lower() in VIDEO_EXT]
def auto_plan(style,files,duration=30,hook=''):
    s=STYLES[style]; remaining=float(duration); clips=[]
    if not 1<=remaining<=180: raise ValueError('Duration must be 1–180 seconds')
    # Round-robin across supplied footage, using each source's successive ranges once.
    inventory=[probe(source(f)) for f in files]; offsets=[0.0]*len(inventory)
    while remaining>.05:
        before=remaining
        for i,meta in enumerate(inventory):
            length=min(s.pace,remaining,meta['duration']-offsets[i])
            if length<.15: continue
            clips.append({'file':meta['name'],'start':round(offsets[i],3),'duration':round(length,3),'title':hook if not clips else '', 'effect':DEFAULTS[s.family], 'transition':'cut'})
            offsets[i]+=length; remaining-=length
        if before-remaining<.05: break
    if not clips: raise ValueError('No usable clips')
    return {'style':style,'format':'9:16','clips':clips,'language':'uz','notes':'Deterministic baseline: sequential source ranges, not semantic selection.'}
def verify_plan(plan):
    style=plan['style']
    if style not in STYLES: raise ValueError('Unknown style')
    if plan.get('format','9:16') not in ('9:16','16:9','1:1'): raise ValueError('Unknown format')
    clips=plan['clips']
    if not 1<=len(clips)<=100: raise ValueError('Choose 1–100 clips')
    total=0; cache={}
    for c in clips:
        name=c['file']; meta=cache.get(name)
        if meta is None: meta=cache[name]=probe(source(name))
        a=float(c['start']); d=float(c['duration'])
        if not math.isfinite(a+d) or a<0 or d<.15 or a+d>meta['duration']+.06: raise ValueError('Clip exceeds source range')
        if len(str(c.get('title','')))>100: raise ValueError('Title too long')
        if c.get('effect','none') not in EFFECTS or c.get('transition','cut') not in TRANSITIONS:raise ValueError('Unsupported effect or transition')
        captions=c.get('captions',[])
        if not isinstance(captions,list) or len(captions)>40: raise ValueError('Maximum 40 captions per clip')
        last=0.0
        for caption in captions:
            start=float(caption['start']); end=float(caption['end']); text=caption['text']
            if not math.isfinite(start+end) or start<last-.001 or end<=start or end>d+.01 or not isinstance(text,str) or not text.strip() or len(text)>100: raise ValueError('Invalid or overlapping caption')
            last=end
        total+=d
    if total>180.05: raise ValueError('Maximum 180 seconds per job')
    return cache
def render(job,plan,quality='preview'):
    j=job_dir(job); style=STYLES[plan['style']]; cache=verify_plan(plan)
    fmt=plan.get('format','9:16')
    w,h={'9:16':(1080,1920),'16:9':(1920,1080),'1:1':(1080,1080)}[fmt]
    if quality=='preview': w,h=w//2,h//2
    (j/'plan.json').write_text(json.dumps(plan,indent=2,ensure_ascii=False))
    event(job,'director','plan.applied',style=style.id,clips=len(plan['clips']),message='Validated edit plan')
    segments=[]
    for i,c in enumerate(plan['clips']):
        p=source(c['file']); d=float(c['duration']); out=j/f'part-{i:03}.mp4'; segments.append(out)
        event(job,'editor','clip.added',index=i,file=p.name,duration=d,start=c['start'],message='Adding source excerpt')
        if style.layout=='fit':
            vf=f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x101723'
        else: vf=f'scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}'
        vf+=',setsar=1,fps=30,'+GRADES[style.grade]
        effect=c.get('effect','none');transition=c.get('transition','cut')
        vf+=filters(effect,w,h,d)
        if effect!='none':event(job,'motion','effect.applied',index=i,effect=effect,message=f'Applying {effect}')
        if c.get('title'):
            # Text file avoids shell/filter interpolation of title content.
            f=j/f'title-{i:03}.txt';f.write_text('\n'.join(textwrap.wrap(str(c['title']).replace('\n',' ')[:100],width=24)),encoding='utf-8')
            vf+=f",drawtext=textfile='{f.name}':expansion=none:fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:fontsize={max(18,w//26)}:fontcolor=white:box=1:boxcolor=0x101723cc:boxborderw=12:x=max(24\\,(w-tw)/2):y=h*0.18:alpha='min(1,t/0.22)':enable='lt(t,3)'"
            vf+=f",drawbox=x={int(w*.075)}:y={int(h*.145)}:w={max(12,int(w*.13))}:h={max(3,h//330)}:color=0x{style.accent}:t=fill:enable='lt(t,3)'"
            event(job,'motion','title.added',index=i,message='Adding title overlay')
        for k,caption in enumerate(c.get('captions',[])):
            f=j/f'caption-{i:03}-{k:03}.txt'
            f.write_text('\n'.join(textwrap.wrap(caption['text'].replace('\n',' '),width=25)),encoding='utf-8')
            st=float(caption['start']); en=float(caption['end'])
            vf+=f",drawtext=textfile='{f.name}':expansion=none:fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:fontsize={max(16,w//29)}:fontcolor=white:box=1:boxcolor=0x101723dd:boxborderw=7:x=max(24\\,(w-tw)/2):y=h*0.53:enable='between(t,{st},{en})'"
            event(job,'captions','caption.added',index=i,message='Adding verified caption')
        vf+=transition_filters(transition,d)
        if transition!='cut':event(job,'editor','transition.applied',index=i,transition=transition,message=transition)
        event(job,'colorist','grade.applied',index=i,message=style.grade)
        args=['ffmpeg','-hide_banner','-loglevel','error','-y','-ss',str(c['start']),'-i',str(p)]
        if not cache[c['file']]['audio']: args+=['-f','lavfi','-i','anullsrc=channel_layout=stereo:sample_rate=48000']
        args+=['-t',str(d),'-map','0:v:0','-map','0:a:0' if cache[c['file']]['audio'] else '1:a:0','-vf',vf,'-af','aresample=48000,apad,alimiter=limit=0.9','-c:v','libx264','-preset','veryfast','-crf','22' if quality=='preview' else '18','-pix_fmt','yuv420p','-threads','2','-c:a','aac','-b:a','160k','-ar','48000','-ac','2',str(out)]
        event(job,'renderer','render.started',index=i,progress=0,message='Encoding segment')
        args[1:1]=['-progress','pipe:1','-nostats']
        last=-1
        with (j/f'ffmpeg-{i:03}.log').open('w') as err:
            proc=subprocess.Popen(args,cwd=j,stdout=subprocess.PIPE,stderr=err,text=True)
            for line in proc.stdout:
                if line.startswith('out_time_us='):
                    try: pct=max(0,min(99,int(int(line.split('=',1)[1])/1e6/d*100)))
                    except ValueError:continue
                    if pct>=last+3:
                        event(job,'renderer','render.progress',index=i,progress=pct,message='Encoding segment');last=pct
            proc.stdout.close()
            if proc.wait():raise RuntimeError(f'FFmpeg failed on segment {i+1}; inspect project log')
        wave=waveform(out)
        event(job,'renderer','clip.rendered',index=i,preview=out.name,waveform=wave,progress=100,message='Segment rendered')
    manifest=j/'concat.txt';manifest.write_text(''.join(f"file '{p.name}'\n" for p in segments))
    out=OUTPUT/f'{job}.mp4'
    event(job,'renderer','export.started',message='Joining video tracks')
    run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','concat','-safe','1','-i',manifest,'-c','copy','-movflags','+faststart',out])
    meta=probe(out); expected=sum(float(c['duration']) for c in plan['clips'])
    if (meta['width'],meta['height'])!=(w,h) or abs(meta['duration']-expected)>.8 or meta['codec']!='h264' or not meta['audio']: raise ValueError('Output QA failed')
    event(job,'qa','export.verified',message='Resolution, H.264 and duration checked',output=out.name,metadata=meta)
    cover=OUTPUT/f'{job}.jpg';run(['ffmpeg','-hide_banner','-loglevel','error','-y','-ss',str(min(0.5,meta['duration']/2)),'-i',out,'-frames:v','1',cover])
    from .exports import export_package
    files=export_package(plan,job,OUTPUT,INPUT)
    event(job,'director','complete',message='Export ready',output=out.name,cover=cover.name,artifacts=files)
    return out
def waveform(p):
    import array
    r=subprocess.run(['ffmpeg','-v','error','-i',str(p),'-vn','-ac','1','-ar','1000','-f','s16le','-'],capture_output=True)
    if r.returncode:return []
    samples=array.array('h');samples.frombytes(r.stdout[:len(r.stdout)//2*2])
    if not samples:return []
    step=max(1,math.ceil(len(samples)/64));return [round(max(abs(x) for x in samples[i:i+step])/32768,3) for i in range(0,len(samples),step)]
def new_job(): return uuid.uuid4().hex[:12]
