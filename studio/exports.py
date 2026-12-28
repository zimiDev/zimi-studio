"""Portable edit decisions, subtitle sidecar and cuts-only Final Cut Pro 7 XML."""
import csv,json,xml.etree.ElementTree as ET
from pathlib import Path
def stamp(s):
    n=round(s*1000);h,n=divmod(n,3600000);m,n=divmod(n,60000);sec,ms=divmod(n,1000)
    return f'{h:02}:{m:02}:{sec:02},{ms:03}'
def export_package(plan,job,out,inp):
    names=[]
    def path(ext):
        p=out/f'{job}.{ext}';names.append(p.name);return p
    path('json').write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf-8')
    with path('csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f);w.writerow(['clip','source','source_in_s','duration_s','timeline_in_s','title','effect','transition'])
        t=0
        for i,c in enumerate(plan['clips']):
            w.writerow([i+1,c['file'],c['start'],c['duration'],round(t,3),c.get('title',''),c.get('effect','none'),c.get('transition','cut')]);t+=float(c['duration'])
    t=0;n=1;lines=[]
    for c in plan['clips']:
        for cap in c.get('captions',[]):
            lines += [str(n),stamp(t+float(cap['start']))+' --> '+stamp(t+float(cap['end'])),cap['text'],''];n+=1
        t+=float(c['duration'])
    if lines:path('srt').write_text('\n'.join(lines),encoding='utf-8')
    if plan.get('post_caption'):path('txt').write_text(plan['post_caption'],encoding='utf-8')
    # Cut-only XML interchange; effects/titles remain in rendered video/plan.
    root=ET.Element('xmeml',version='5');seq=ET.SubElement(root,'sequence',id='sequence-1')
    def add(el,key,val):return ET.SubElement(el,key).__setattr__('text',str(val))
    add(seq,'name','ZIMI Studio cuts');add(seq,'duration',round(t*30));rate=ET.SubElement(seq,'rate');add(rate,'timebase',30);add(rate,'ntsc','FALSE')
    media=ET.SubElement(seq,'media');video=ET.SubElement(media,'video');track=ET.SubElement(video,'track')
    offset=0
    for i,c in enumerate(plan['clips']):
        clip=ET.SubElement(track,'clipitem',id=f'clip-{i+1}');n=round(float(c['duration'])*30);a=round(float(c['start'])*30)
        add(clip,'name',c['file']);add(clip,'duration',n);add(clip,'start',offset);add(clip,'end',offset+n);add(clip,'in',a);add(clip,'out',a+n)
        file=ET.SubElement(clip,'file',id=f'file-{i+1}');add(file,'name',c['file']);add(file,'pathurl',(inp/c['file']).resolve().as_uri())
        offset+=n
    ET.ElementTree(root).write(path('xml'),encoding='utf-8',xml_declaration=True)
    return names


def export_timeline_package(tl,job,out,inp):
    """Sidecars of a zimi.timeline/1 project: JSON, CSV EDL, SRT, post caption and cuts-only XML."""
    from .timeline import video_layout,item_duration
    names=[]
    def path(ext):
        p=out/f'{job}.{ext}';names.append(p.name);return p
    items=tl['tracks']['video'];layout=video_layout(tl)
    path('json').write_text(json.dumps(tl,ensure_ascii=False,indent=2),encoding='utf-8')
    with path('csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f);w.writerow(['clip','source','source_in_s','source_out_s','timeline_in_s','timeline_out_s','speed','effect','transition'])
        for i,(c,(a,b)) in enumerate(zip(items,layout)):
            ramp=c.get('ramp')
            name=c['file']
            if name[:1] in '=+-@':name="'"+name  # spreadsheet formula guard
            w.writerow([i+1,name,c['in'],c['out'],a,b,f"{ramp['from']}->{ramp['to']}" if ramp else c.get('speed',1.0),c.get('effect','none'),(c.get('transition') or {}).get('type','cut')])
    caps=sorted(tl['tracks']['captions'],key=lambda c:c['start'])
    srt=out/f'{job}.srt'
    if caps:
        path('srt').write_text('\n'.join(f"{n}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}\n" for n,c in enumerate(caps,1)),encoding='utf-8')
    else:srt.unlink(missing_ok=True)
    txt=out/f'{job}.txt'
    if tl['meta'].get('post_caption'):path('txt').write_text(tl['meta']['post_caption'],encoding='utf-8')
    else:txt.unlink(missing_ok=True)
    root=ET.Element('xmeml',version='5');seq=ET.SubElement(root,'sequence',id='sequence-1')
    def add(el,key,val):ET.SubElement(el,key).text=str(val)
    def rate(el):r=ET.SubElement(el,'rate');add(r,'timebase',30);add(r,'ntsc','FALSE')
    add(seq,'name','ZIMI Studio cuts');add(seq,'duration',round((layout[-1][1] if layout else 0)*30));rate(seq)
    media=ET.SubElement(seq,'media');video=ET.SubElement(media,'video');track=ET.SubElement(video,'track')
    offset=0;ids={}
    for i,c in enumerate(items):
        n=round(item_duration(c)*30);a=round(c['in']*30)
        clip=ET.SubElement(track,'clipitem',id=f'clip-{i+1}')
        add(clip,'name',c['file']);add(clip,'duration',n);rate(clip);add(clip,'start',offset);add(clip,'end',offset+n);add(clip,'in',a);add(clip,'out',a+n)
        fid=ids.get(c['file'])
        if fid:ET.SubElement(clip,'file',id=fid)
        else:
            fid=ids[c['file']]=f'file-{len(ids)+1}'
            file=ET.SubElement(clip,'file',id=fid);add(file,'name',c['file']);add(file,'pathurl',(inp/c['file']).resolve().as_uri())
        offset+=n
    ET.ElementTree(root).write(path('xml'),encoding='utf-8',xml_declaration=True)
    return names
