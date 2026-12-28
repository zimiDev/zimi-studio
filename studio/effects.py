"""Testable FFmpeg effects and editorial presets. No generative or external assets."""
EFFECTS=('none','fade','zoom-in','zoom-out','slide-up','vignette','mono','warm-glow','letterbox','film-grain','soft-focus','crisp','cool-glow','desaturate','pan-left','pan-right','framed','high-contrast')
TRANSITIONS=('cut','fade-black','fade-white')
# Catalog families deliberately map to a defined, achievable effect; per-clip overrides allowed.
DEFAULTS={'Brand':'zoom-in','Technology':'none','Commerce':'fade','Creator':'none','Education':'none','Motion':'slide-up','Film':'vignette','Lifestyle':'warm-glow','Social':'zoom-out','Business':'none'}
def filters(effect,w,h,d):
    f=min(.35,d/3)
    if effect=='fade':return f',fade=t=in:st=0:d={f:.3f}'
    if effect in ('zoom-in','zoom-out'):
        # Constant-size zoompan; starts/ends at 1.0 / 1.10.
        z=f"min(1.10,1+on*0.10/{max(1,round(d*30)-1)})" if effect=='zoom-in' else f"max(1,1.10-on*0.10/{max(1,round(d*30)-1)})"
        return f",zoompan=z='{z}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={w}x{h}:fps=30"
    if effect=='slide-up':
        # Purposeful vertical composition move, not a simulated UI action.
        return f",scale={w}:{h+max(8,h//16)},crop={w}:{h}:0:'(in_h-out_h)*max(0,1-t/{max(.1,min(d,.8))})'"
    if effect=='vignette':return ',vignette=PI/5'
    if effect=='mono':return ',hue=s=0'
    if effect=='warm-glow':return ',eq=brightness=0.025:saturation=1.04'
    if effect=='letterbox':return ',drawbox=x=0:y=0:w=iw:h=ih*0.07:color=black:t=fill,drawbox=x=0:y=ih*0.93:w=iw:h=ih*0.07:color=black:t=fill'
    if effect=='film-grain':return ',noise=alls=5:allf=t+u'
    if effect=='soft-focus':return ',gblur=sigma=1.15'
    if effect=='crisp':return ',unsharp=5:5:0.6:5:5:0.0'
    if effect=='cool-glow':return ',colorbalance=bs=0.025:rs=-0.015,eq=brightness=0.01'
    if effect=='desaturate':return ',eq=saturation=0.55'
    if effect in ('pan-left','pan-right'):
        large=w+max(8,(w//16)//2*2)
        expr=f"(in_w-out_w)*min(1,t/{max(.1,d):.3f})" if effect=='pan-right' else f"(in_w-out_w)*max(0,1-t/{max(.1,d):.3f})"
        return f",scale={large}:{h},crop={w}:{h}:'{expr}':0"
    if effect=='framed':
        ww=(int(w*.89)//2)*2;hh=(int(h*.89)//2)*2
        return f',scale={ww}:{hh},pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x101923'
    if effect=='high-contrast':return ',eq=contrast=1.16:saturation=0.92'
    return ''
def transition_filters(transition,d):
    if transition=='cut':return ''
    color='white' if transition=='fade-white' else 'black';f=min(.18,d/4)
    return f',fade=t=in:st=0:d={f:.3f}:color={color},fade=t=out:st={max(0,d-f):.3f}:d={f:.3f}:color={color}'
