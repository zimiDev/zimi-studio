"""Timeline renderer: cached per-clip segments, then composite, master audio, encode and QA.

Public API: ``render_timeline``, ``render_frame``, ``qa``, ``Cancelled``, ``QAError``.
Speed ramps change speed linearly in output time (continuous, not stepped); their source
audio is muted.
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import encoders, sound, subtitles
from . import engine as e
from . import timeline as T
from .presets import STYLE_PRESETS, effect_filter, motion_filter, xfade_args

FPS = 30
PEAK_LIMIT = -1.0       # dBTP: the delivered file must not exceed this
PEAK_CEILING = -1.5     # dBFS of the oversampled master limiter; lowered if the encoder overshoots
SPF = 1600  # audio samples per video frame at 48 kHz
RENDER_VERSION = 1
_FLAG = None


class Cancelled(RuntimeError):
    """The operator cancelled the render."""


class QAError(RuntimeError):
    """A critical quality check failed."""


# --------------------------------------------------------------------------- processes

def _check(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise Cancelled('Render cancelled')


def _ffmpeg(args, cwd=None, cancel_event=None, progress=None, seconds=None, level='error', env=None):
    """Run ffmpeg, kill it on cancel, report progress (0..1).  Returns stderr text."""
    _check(cancel_event)
    cmd = ['ffmpeg', '-hide_banner', '-nostdin', '-loglevel', level, '-nostats', '-y']
    if progress:
        cmd += ['-progress', 'pipe:1']
    cmd += [str(a) for a in args]
    done = threading.Event()
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE if progress else subprocess.DEVNULL, stderr=err, env=env)

        def watch():
            while not done.is_set():
                if cancel_event.wait(0.1):
                    proc.kill()
                    return

        if cancel_event is not None:
            threading.Thread(target=watch, daemon=True).start()
        try:
            if progress:
                for line in proc.stdout:
                    if line.startswith(b'out_time_us=') and seconds:
                        try:
                            progress(max(0.0, min(1.0, int(line.split(b'=')[1]) / 1e6 / seconds)))
                        except ValueError:
                            pass
                proc.stdout.close()
            code = proc.wait()
        finally:
            done.set()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        err.seek(0)
        text = err.read().decode('utf-8', 'replace')
    _check(cancel_event)
    if code:
        raise RuntimeError('FFmpeg failed: ' + text[-1500:])
    return text


def _graph_flag():
    """ffmpeg >= 7 reads option values from files with -/name."""
    global _FLAG
    if _FLAG is None:
        out = subprocess.run(['ffmpeg', '-version'], capture_output=True, text=True).stdout
        m = re.match(r'ffmpeg version n?(\d+)', out)
        _FLAG = '-/filter_complex' if not m or int(m.group(1)) >= 7 else '-filter_complex_script'
    return _FLAG


def _graph(work, name, parts):
    path = Path(work) / name
    path.write_text(';\n'.join(parts), encoding='utf-8')
    return [_graph_flag(), path]


# --------------------------------------------------------------------------- expressions

def _keyframe_expr(keys, var='T'):
    """Piecewise eased interpolation as a flat sum (holds before the first and after the last key)."""
    terms = [f"{keys[0]['v']}*lt({var},{keys[0]['t']})"]
    for a, b in zip(keys, keys[1:]):
        u = f"(({var}-{a['t']})/{round(b['t'] - a['t'], 4)})"
        ease = a.get('ease', 'ease-in-out')
        f = {'linear': u, 'ease-in': f'{u}*{u}', 'ease-out': f'(1-(1-{u})*(1-{u}))',
             'ease-in-out': f'{u}*{u}*(3-2*{u})', 'hold': '0'}[ease]
        terms.append(f"gte({var},{a['t']})*lt({var},{b['t']})*({a['v']}+({b['v'] - a['v']})*{f})")
    terms.append(f"{keys[-1]['v']}*gte({var},{keys[-1]['t']})")
    return '(' + '+'.join(terms) + ')'


def _geometry_filter(kfs, w, h, position=True):
    """scale / rotate (and optionally x / y) keyframes as one sub-pixel transform."""
    use = {p: kfs.get(p) for p in ('scale', 'rotate', 'x', 'y')}
    if not position:
        use['x'] = use['y'] = None
    if not any(use.values()):
        return ''
    expr = {p: _keyframe_expr(k) if k else None for p, k in use.items()}
    exits = bool(use['x'] or use['y'] or use['rotate']) or any(k['v'] < 1 for k in use['scale'] or [])
    return motion_filter(w, h, scale=expr['scale'] or '1', dx=expr['x'] or '0', dy=expr['y'] or '0',
                         angle=expr['rotate'] or '0', pad=1.04 if exits else 1.0)


def _atempo(speed):
    chain = []
    while speed > 2.0 + 1e-9:
        chain.append('atempo=2.0')
        speed /= 2.0
    while speed < 0.5 - 1e-9:
        chain.append('atempo=0.5')
        speed *= 2.0
    if abs(speed - 1) > 1e-6:
        chain.append(f'atempo={speed:.6f}')
    return chain


# --------------------------------------------------------------------------- context

class _Ctx:
    def __init__(self, job, tl, quality, encoder, cancel_event, size=None):
        if quality not in ('preview', 'full'):
            raise ValueError('quality must be preview or full')
        T.validate(tl)
        self.job, self.tl, self.quality, self.cancel = job, tl, quality, cancel_event
        self.encoder = encoders.resolve(encoder)
        w, h = T.FORMATS[tl['format']]
        if quality == 'preview':
            w, h = w // 2, h // 2
        if size:
            w, h = size
        self.w, self.h = w // 2 * 2, h // 2 * 2
        self.style = STYLE_PRESETS[tl['style']]
        self.brand = subtitles.load_brand(tl)
        self.theme = subtitles.theme(tl, self.brand)
        self.accent = self.theme['accent']
        self.portrait = self.h > self.w * 1.15
        self.dir = e.job_dir(job)
        self.segments = self.dir / 'segments'
        self.segments.mkdir(exist_ok=True)
        self.items = tl['tracks']['video']
        self.layout = T.video_layout(tl)
        self.frames = [max(1, round(b * FPS) - round(a * FPS)) for a, b in self.layout]
        # start frame and incoming overlap of every clip, identical for picture and sound
        self.starts, self.overlaps, total = [], [], 0
        for i, it in enumerate(self.items):
            tr = it.get('transition') or {'type': 'cut', 'duration': 0}
            ov = 0
            if i and tr['type'] != 'cut':
                ov = max(0, min(round(tr['duration'] * FPS), self.frames[i] - 1, total - 1))
            self.overlaps.append(ov)
            self.starts.append(total - ov)
            total += self.frames[i] - ov
        self.video_frames = total
        self.total_frames = max(total, round(T.duration(tl) * FPS))
        self.total = self.total_frames / FPS
        if not self.total_frames:
            raise ValueError('Timeline is empty')

    def event(self, agent, action, **data):
        e.event(self.job, agent, action, **data)


# --------------------------------------------------------------------------- stage 1: segments

def _display_size(path):
    """(width, height) as FFmpeg shows them, i.e. after rotation metadata (phone footage)."""
    r = json.loads(e.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_streams', '-of', 'json', path]).stdout)
    v = r['streams'][0]
    w, h = v['width'], v['height']
    turn = next((d['rotation'] for d in v.get('side_data_list', []) if 'rotation' in d), 0)
    return (h, w) if round(float(turn)) % 180 == 90 else (w, h)

def _fit_filter(ctx, item):
    w, h = ctx.w, ctx.h
    mode = item.get('fit') or ctx.style['fit']
    if mode == 'fill':
        rf = item.get('reframe') or {}
        x = rf.get('x', .5)
        if rf.get('path'):            # crop follows the subject over clip time
            x = _keyframe_expr([{'t': k['t'], 'v': k['x'], 'ease': 'linear'} for k in rf['path']], 't')
        return (f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=bicubic,"
                f"crop={w}:{h}:x='(iw-ow)*{x}':y='(ih-oh)*{rf.get('y', .5)}',setsar=1")
    src_w, src_h = _display_size(T.media_path(item['file']))
    if abs(src_w / src_h - w / h) < 0.01:
        return f'scale={w}:{h}:flags=bicubic,setsar=1'  # same shape: no background needed
    fg = f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=bicubic'
    bg = ctx.style['background']
    if bg in ('blur', 'tint'):
        small_w, small_h = max(16, w // 12 * 2), max(16, h // 12 * 2)
        tint = f',drawbox=x=0:y=0:w=iw:h=ih:color=0x{ctx.accent}@0.30:t=fill' if bg == 'tint' else ''
        return (f'split[bg0][fg0];[bg0]scale={small_w}:{small_h}:force_original_aspect_ratio=increase,'
                f'crop={small_w}:{small_h},gblur=sigma=4,eq=brightness=-0.16:saturation=0.8{tint},scale={w}:{h},setsar=1[bg1];'
                f'[fg0]{fg},setsar=1[fg1];[bg1][fg1]overlay=(W-w)/2:(H-h)/2:format=yuv420')
    if bg == 'accent':
        rgb = [int(ctx.accent[i:i + 2], 16) for i in (0, 2, 4)]
        color = ''.join(f'{int(c * .34):02X}' for c in rgb)
    else:
        color = {'dark': '0E121A', 'light': 'E8E4DB'}.get(bg, '101723')
    return f'{fg},pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x{color},setsar=1'


def _generated(ctx, item):
    """Motion-mode scenes are finished artwork: no style grade or frame, so palette colours stay exact."""
    return item['file'].startswith(f'motion-{ctx.job}-')


def _segment_key(ctx, item, frames):
    src = T.media_path(item['file'])
    st = src.stat()
    data = {'v': RENDER_VERSION, 'item': {k: item.get(k) for k in (
        'file', 'in', 'out', 'speed', 'ramp', 'fit', 'reframe', 'effect', 'keyframes', 'volume', 'mute')
        } | {k: item[k] for k in ('smooth', 'stabilize', 'freeze') if item.get(k)},
        'source': [str(src), st.st_size, st.st_mtime_ns], 'size': [ctx.w, ctx.h], 'frames': frames,
        'style': ctx.style, 'accent': ctx.accent, 'quality': ctx.quality, 'encoder': ctx.encoder}
    if item.get('stabilize'):
        # Do not reuse unstable motion estimates cached by the old parallel detector.
        data['stabilizer_version'] = 2
    return hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _stabilization_env():
    # Older libvidstab appends measurements in OpenMP scheduling order
    # (upstream georgmartius/vid.stab#111/#148). Serialize its motion detection
    # without changing the parent environment or FFmpeg encoder thread count.
    return {**os.environ, 'OMP_NUM_THREADS': '1', 'OMP_THREAD_LIMIT': '1'}


def _stabilizer(ctx, src, item, length, work):
    """vidstab second-pass filter for this range (motion measured first), or deshake without vidstab."""
    strength = item['stabilize']
    try:
        _ffmpeg(['-ss', item['in'], '-t', round(length, 4), '-i', src, '-an', '-vf',
                 f'vidstabdetect=shakiness={round(4 + 6 * strength)}:accuracy=12:result=shake.trf', '-f', 'null', '-'],
                cwd=work, cancel_event=ctx.cancel, env=_stabilization_env())
        return (f'vidstabtransform=input=shake.trf:smoothing={round(6 + 34 * strength)}:optzoom=1:interpol=bicubic,'
                'unsharp=5:5:0.4:3:3:0')
    except RuntimeError as ex:
        if isinstance(ex, Cancelled):
            raise
        reach = 16 * max(1, round(4 * strength))
        return f'deshake=rx={reach}:ry={reach}:edge=mirror'


def _render_segment(ctx, item, frames, out, threads):
    src = T.media_path(item['file'])
    info = T.media_info(item['file'])
    length = item['out'] - item['in']
    ramp = item.get('ramp')
    speed = item.get('speed', 1.0)
    chain = ['[0:v]setpts=PTS-STARTPTS']
    freeze = item.get('freeze')
    slowest = min(ramp['from'], ramp['to']) if ramp else speed
    if ramp and abs(ramp['from'] - ramp['to']) > 1e-6:
        s0, s1 = ramp['from'], ramp['to']
        a = (s1 - s0) / (2 * (length / ((s0 + s1) / 2)))
        chain.append(f"setpts='(sqrt(max(0,{s0 * s0:.6f}+{4 * a:.8f}*PTS*TB))-{s0})/({2 * a:.8f})/TB'")
    else:
        if ramp:
            speed = ramp['from']
        if abs(speed - 1) > 1e-6:
            chain.append(f'setpts=PTS/{speed}')
    if item.get('smooth') and slowest < 1 and not freeze:
        # Motion-compensated in-between frames, computed at output size to keep it affordable.
        chain.append(f'scale=w={ctx.w * 2}:h={ctx.h * 2}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
                     f'minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1')
    if freeze:
        chain.append('trim=end_frame=1')
    chain += [f'fps={FPS}', f'tpad=stop_mode=clone:stop_duration={freeze + 1 if freeze else 3}', f'trim=end_frame={frames}',
              f'setpts=N/{FPS}/TB', _fit_filter(ctx, item),
              'null' if _generated(ctx, item) else ctx.style['grade'], 'format=yuv420p']
    fx = effect_filter(item.get('effect', 'none'), ctx.w, ctx.h, frames, ctx.accent)
    if fx:
        chain += [fx, 'format=yuv420p']
    kfs = item.get('keyframes') or {}
    geometry = _geometry_filter(kfs, ctx.w, ctx.h)
    if geometry:
        chain.append(geometry)
    if kfs.get('opacity'):
        o = _keyframe_expr(kfs['opacity'], 't')
        chain.append(f"eq=contrast='{o}':saturation='{o}':brightness='-0.4392*(1-{o})':eval=frame")
    chain.append(f'format=yuv420p,setpts=N/{FPS}/TB' + encoders.filter_suffix(ctx.encoder) + '[v]')
    video = chain[0] + ',' + ','.join(chain[1:])

    args = [*encoders.global_args(ctx.encoder), '-ss', item['in'], '-t', round(length, 4), '-i', src]
    samples = frames * SPF
    audible = info.get('audio') and not item.get('mute') and not ramp and not freeze and item.get('volume', 1.0) > 0
    if audible:
        a = ['[0:a:0]asetpts=PTS-STARTPTS', 'aresample=48000', 'aformat=sample_fmts=fltp:channel_layouts=stereo',
             *_atempo(speed), f"volume={item.get('volume', 1.0)}"]
    else:
        args += ['-f', 'lavfi', '-t', frames / FPS, '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
        a = ['[1:a]anull']
    a += ['apad', f'atrim=end_sample={samples}', 'asetpts=N/SR/TB[a]']

    tmp = out.with_name(f'.{out.stem}.{os.getpid()}.{threading.get_ident()}.mp4')
    try:
        with tempfile.TemporaryDirectory(dir=ctx.dir, prefix='work-') as work:
            stabilize_env = None
            if item.get('stabilize') and not freeze:
                stabilizer = _stabilizer(ctx, src, item, length, work)
                video = video.replace('[0:v]', f'[0:v]{stabilizer},', 1)
                if stabilizer.startswith('vidstabtransform='):
                    stabilize_env = _stabilization_env()
            _ffmpeg([*args, *_graph(work, 'seg.txt', [video, a[0] + ',' + ','.join(a[1:])]),
                     '-map', '[v]', '-map', '[a]', '-frames:v', frames, '-r', FPS,
                     *encoders.video_args(ctx.encoder, 'segment-preview' if ctx.quality == 'preview' else 'segment'),
                     '-threads', threads, '-c:a', 'aac', '-b:a', '224k', '-ar', '48000', '-ac', '2',
                     '-movflags', '+faststart', tmp], cwd=work, cancel_event=ctx.cancel, env=stabilize_env)
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)


def _waveform(path, seconds):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-ac', '1', '-ar', '8000', '-f', 's16le', '-'],
                       capture_output=True)
    samples = array.array('h')
    samples.frombytes(r.stdout[:len(r.stdout) // 2 * 2])
    if r.returncode or not samples:
        return []
    n = max(64, min(200, int(seconds * 20)))
    size = len(samples)
    out = []
    for i in range(n):
        chunk = samples[i * size // n:max(i * size // n + 1, (i + 1) * size // n)]
        out.append(round(max((abs(x) for x in chunk), default=0) / 32768, 3))
    return out


def _build_segments(ctx, indices, emit=True, progress=None):
    """Render (or reuse) the segments of the given clip indices.  Returns {index: path}."""
    keys = {i: _segment_key(ctx, ctx.items[i], ctx.frames[i]) for i in indices}
    paths = {i: ctx.segments / f'{k}.mp4' for i, k in keys.items()}
    unique = {}
    for i, k in keys.items():
        unique.setdefault(k, []).append(i)
    cpus = os.cpu_count() or 2
    workers = max(1, min(3, cpus // 2, len(unique) or 1))
    threads = max(1, cpus // workers)
    done = [0]
    total = sum(ctx.frames[i] for i in indices) or 1

    def one(idx):
        i = idx[0]
        _check(ctx.cancel)
        out = paths[i]
        cached = out.is_file() and out.stat().st_size > 0
        if not cached:
            _render_segment(ctx, ctx.items[i], ctx.frames[i], out, threads)
        return cached

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one, idx): idx for idx in unique.values()}
        try:
            for future in as_completed(futures):
                cached = future.result()
                for i in futures[future]:
                    item = ctx.items[i]
                    done[0] += ctx.frames[i]
                    if emit:
                        ctx.event('colorist', 'grade.applied', index=i, target=item['id'], style=ctx.tl['style'],
                                  message=f'Grade of style {ctx.tl["style"]}')
                        if item.get('effect', 'none') != 'none':
                            ctx.event('motion', 'effect.applied', index=i, target=item['id'], effect=item['effect'],
                                      message=f'Effect {item["effect"]}')
                        ctx.event('editor', 'segment.rendered', index=i, target=item['id'], preview=paths[i].name,
                                  waveform=_waveform(paths[i], ctx.frames[i] / FPS), cached=cached,
                                  message=f'Clip {i + 1} ' + ('reused from cache' if cached else 'rendered'))
                    if progress:
                        progress(done[0] / total)
        except BaseException:
            for f in futures:
                f.cancel()
            raise
    return paths


# --------------------------------------------------------------------------- treatment layer

def _treatment_png(ctx, work):
    """One RGBA frame generated by geq for the style's overlay treatment, or None."""
    kind = ctx.style['overlay']
    if kind in ('none', 'grain') or (ctx.items and all(_generated(ctx, i) for i in ctx.items)):
        return None
    w, h = ctx.w, ctx.h
    u = min(w, h)
    acc = tuple(int(ctx.accent[i:i + 2], 16) for i in (0, 2, 4))
    white, black, cream = (255, 255, 255), (0, 0, 0), (232, 226, 212)
    px = lambda frac: max(2, round(u * frac))
    edge = lambda t: f'lt(min(min(X,W-1-X),min(Y,H-1-Y)),{t})'
    layers = []  # (mask expression, rgb, alpha 0..255)
    if kind == 'vignette':
        layers = [('1', black, "170*clip((hypot((X-W/2)/(W/2),(Y-H/2)/(H/2))-0.62)/0.75,0,1)")]
    elif kind == 'letterbox':
        layers = [('lt(Y,H*0.065)+gt(Y,H*0.935)', black, 255)]
    elif kind == 'border':
        layers = [(edge(px(.022)), acc, 255)]
    elif kind == 'border-thin':
        m = px(.035)
        layers = [(f'{edge(m + px(.004))}*not({edge(m)})', white, 215)]
    elif kind == 'frame':
        layers = [(edge(px(.028)), (16, 20, 28), 255),
                  (f'{edge(px(.034))}*not({edge(px(.028))})', acc, 255)]
    elif kind == 'corners':
        m, t, ln = px(.04), px(.01), px(.14)
        corner = f'lt(min(X,W-1-X),{m + ln})*lt(min(Y,H-1-Y),{m + ln})'
        layers = [(f'{corner}*gte(min(X,W-1-X),{m})*gte(min(Y,H-1-Y),{m})*(lt(min(X,W-1-X),{m + t})+lt(min(Y,H-1-Y),{m + t}))',
                   acc, 255)]
    elif kind == 'topbar':
        layers = [(f'lt(Y,{px(.022)})', acc, 255)]
    elif kind == 'sidebar':
        layers = [(f'lt(X,{px(.026)})', acc, 255), (f'gte(X,{px(.026)})*lt(X,{px(.036)})', black, 120)]
    elif kind == 'scanlines':
        step = max(3, h // 270)
        layers = [(f'lt(mod(Y,{step}),{max(1, step // 3)})', black, 80), (edge(px(.006)), acc, 200)]
    elif kind == 'halftone':
        cell = px(.022)
        dot = f'lt(hypot(mod(X+{cell // 2}*mod(floor(Y/{cell}),2),{cell})-{cell / 2},mod(Y,{cell})-{cell / 2}),{cell * .3:.1f})'
        fall = f'clip((abs(Y-H/2)/(H/2)-0.5)*2.2,0,1)'
        layers = [(dot, black, f'190*{fall}'), (edge(px(.012)), black, 255)]
    elif kind == 'glass':
        top, bot = 'lt(Y,H*0.075)', 'gt(Y,H*0.90)'
        layers = [(f'{top}+{bot}', white, "46+30*(X/W)"),
                  (f'between(Y,H*0.075,H*0.075+{px(.003)})+between(Y,H*0.90-{px(.003)},H*0.90)', white, 190)]
    elif kind == 'grid':
        cell = px(.11)
        layers = [(f'lt(mod(X,{cell}),{px(.0022)})+lt(mod(Y,{cell}),{px(.0022)})', white, 40),
                  (f'lt(hypot(mod(X+{cell / 2},{cell})-{cell / 2},mod(Y+{cell / 2},{cell})-{cell / 2}),{px(.008)})', acc, 170)]
    elif kind == 'paper':
        m = px(.028)
        layers = [('1', (120, 96, 60), 'random(1)*46'), (edge(f'{m}+random(2)*{px(.008)}'), cream, 255)]
    elif kind == 'ticker':
        layers = [('gt(Y,H*0.925)', (12, 16, 24), 235), (f'between(Y,H*0.925-{px(.007)},H*0.925)', acc, 255),
                  (f'between(X,W*0.06,W*0.09)*between(Y,H*0.948,H*0.962)', acc, 255)]
    elif kind == 'splitline':
        layers = [(f'between(Y,H*0.075,H*0.075+{px(.006)})*between(X,W*0.08,W*0.47)', acc, 255),
                  (f'between(Y,H*0.075,H*0.075+{px(.006)})*between(X,W*0.53,W*0.92)', white, 230),
                  (f'between(X,W/2-{px(.002)},W/2+{px(.002)})*between(Y,H*0.055,H*0.095)', white, 230)]
    elif kind == 'slashes':
        s = px(.34)
        stripes = f'lt(mod(X+Y,{px(.07)}),{px(.034)})'
        layers = [(f'lt(X+Y,{s})*{stripes}', acc, 235), (f'gt(X+Y,W+H-{s})*{stripes}', acc, 235)]
    elif kind == 'magazine':
        m = px(.045)
        layers = [(f'lt(X,{m})+gt(X,W-{m})+lt(Y,H*0.07)+gt(Y,H*0.955)', cream, 255),
                  (f'between(Y,H*0.052,H*0.052+{px(.004)})*between(X,{m},W-{m})', (28, 28, 30), 255)]
    else:
        return None
    exprs = {'r': '0', 'g': '0', 'b': '0', 'a': '0'}
    for mask, rgb, alpha in layers:  # later layers paint over earlier ones
        for ch, value in (('r', rgb[0]), ('g', rgb[1]), ('b', rgb[2]), ('a', alpha)):
            exprs[ch] = f'if(gt({mask},0),{value},{exprs[ch]})'
    out = Path(work) / 'treatment.png'
    geq = ':'.join(f"{k}='{v}'" for k, v in exprs.items())
    _ffmpeg(['-f', 'lavfi', '-i', f'color=black:s={w}x{h}:d=1,format=rgba,geq={geq}', '-frames:v', '1', out],
            cancel_event=ctx.cancel)
    return out


# --------------------------------------------------------------------------- stage 2: picture

def _overlay_box(ctx, item, size):
    w, h = ctx.w, ctx.h
    layout = item.get('layout', 'full')
    if layout == 'full':
        return 0, 0, w, h, 0
    if layout in ('split-top', 'split-bottom'):
        half = h // 4 * 2
        return 0, 0 if layout == 'split-top' else h - half, w, half, 0
    border = 0 if item.get('key') else max(2, round(min(w, h) * .006))
    bw = w * (.40 if ctx.portrait else .30)
    aspect = size[1] / size[0]
    bh = bw * aspect
    if bh > h * .28:
        bh = h * .28
        bw = bh / aspect
    bw, bh = int(bw) // 2 * 2, int(bh) // 2 * 2
    ow, oh = bw + 2 * border, bh + 2 * border
    x = int(w * .06) if layout.endswith('l') else int(w - ow - w * .07)
    if layout.startswith('pip-t'):
        y = int(h * (.125 if ctx.brand and ctx.brand['logo'] else .10))
    else:
        y = int(h * (.64 if ctx.portrait else .90) - oh)
    return x, y, bw, bh, border


def _overlay_parts(ctx, n, item, k, base, out):
    """Filters placing overlay ``item`` (input ``k``) over ``base``."""
    meta = T.media_info(item['file'], ('video', 'image'))
    x, y, bw, bh, border = _overlay_box(ctx, item, _display_size(T.media_path(item['file'], ('video', 'image'))))
    start, length = item['start'], item['out'] - item['in']
    end = start + length
    kfs = item.get('keyframes') or {}
    chain = [f'[{k}:v]setpts=PTS-STARTPTS', f'fps={FPS}',
             f'scale={bw}:{bh}:force_original_aspect_ratio=increase', f'crop={bw}:{bh}', 'setsar=1']
    grade = 'null' if meta.get('image') else ctx.style['grade']
    geometry = _geometry_filter(kfs, bw, bh, position=False)
    key = item.get('key')
    if key:
        # The matte comes from the untouched colours; the grade is applied to the picture only.
        if geometry:
            chain += ['format=yuv420p', geometry]
        r, g, b = (int(key['color'][i:i + 2], 16) for i in (1, 3, 5))
        spill = f",despill=type={'green' if g > b else 'blue'}" if max(g, b) > r else ''
        head = chain[0] + ',' + ','.join(chain[1:])
        keyed = [f'{head},format=yuv444p,split[ka{n}][kb{n}]',
                 f"[ka{n}]chromakey=color=0x{key['color'][1:]}:similarity={key['similarity']}:blend={key['blend']},format=yuva444p,alphaextract[km{n}]",
                 f'[kb{n}]format=gbrap{spill},format=yuv420p,{grade},format=yuva420p[kc{n}]']
        chain = [f'[kc{n}][km{n}]alphamerge', 'format=yuva420p']
    else:
        keyed = []
        chain.append(grade)
        if geometry:
            chain += ['format=yuv420p', geometry]
        chain.append('format=yuva420p')
    if border:
        chain.append(f'pad={bw + 2 * border}:{bh + 2 * border}:{border}:{border}:color=white')
    if kfs.get('opacity'):
        o = _keyframe_expr(kfs['opacity'])
        chain.append(f"geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='alpha(X,Y)*{o}'")
    fade = 0.0
    tr = item.get('transition') or {}
    if tr.get('type', 'cut') != 'cut':
        fade = min(float(tr.get('duration', .25)), length / 2)
        if fade > 0:
            chain.append(f'fade=t=in:st=0:d={fade:.3f}:alpha=1,fade=t=out:st={length - fade:.3f}:d={fade:.3f}:alpha=1')
    chain.append(f'setpts=PTS+{start}/TB')
    parts = [*keyed, chain[0] + ',' + ','.join(chain[1:]) + f'[ov{n}]']
    rel = f'(t-{start})'
    px = f"{x}+{ctx.w}*{_keyframe_expr(kfs['x'], rel)}" if kfs.get('x') else str(x)
    py = f"{y}+{ctx.h}*{_keyframe_expr(kfs['y'], rel)}" if kfs.get('y') else str(y)
    enable = f"enable='gte(t,{start - .001:.3f})*lt(t,{end - .001:.3f})'"
    if border:
        off = border * 3
        shadow = (f'color=c=black:s={bw + 2 * border}x{bh + 2 * border}:r={FPS}:d={length:.3f},format=yuva420p,'
                  f'colorchannelmixer=aa=0.38,setpts=PTS+{start}/TB[sh{n}]')
        parts.append(shadow)
        parts.append(f"{base}[sh{n}]overlay=x='{px}+{off}':y='{py}+{off}':eof_action=pass:{enable}[shb{n}]")
        base = f'[shb{n}]'
    parts.append(f"{base}[ov{n}]overlay=x='{px}':y='{py}':eof_action=pass:format=yuv420:{enable}{out}")
    return parts


def _copy_fonts(ctx, work):
    """libass fontsdir: a local copy of the brand fonts (avoids escaping library paths)."""
    fonts = Path(work) / 'fonts'
    fonts.mkdir(exist_ok=True)
    if ctx.brand and ctx.brand['fonts_dir']:
        for f in ctx.brand['fonts_dir'].iterdir():
            if f.suffix.lower() in ('.ttf', '.otf') and f.is_file() and not f.is_symlink():
                shutil.copyfile(f, fonts / f.name)


def _video_graph(ctx, work, paths, indices, with_text=True):
    """Inputs and filter chains of the composite for the clips in ``indices``.

    Output label is [vout]; timestamps are absolute timeline seconds.
    """
    inputs, parts = [], []
    n_inputs = 0

    def add_input(*args):
        nonlocal n_inputs
        inputs.extend(args)
        n_inputs += 1
        return n_inputs - 1

    tb = f'settb=1/{FPS},setpts=N,format=yuv420p'
    acc = None
    t0 = ctx.starts[indices[0]] if indices else 0
    length = 0
    for i in indices:
        k = add_input('-i', paths[i])
        parts.append(f'[{k}:v]fps={FPS},{tb}[s{i}]')
        if acc is None:
            acc, length = f'[s{i}]', ctx.frames[i]
            continue
        ov = ctx.overlaps[i]
        if ov:
            kind = ctx.items[i]['transition']['type']
            parts.append(f'{acc}[s{i}]xfade={xfade_args(kind)}:duration={ov / FPS:.5f}:offset={(length - ov) / FPS:.5f},'
                         f'fps={FPS},{tb}[x{i}]')
        else:
            parts.append(f'{acc}[s{i}]concat=n=2:v=1:a=0,{tb}[x{i}]')
        acc, length = f'[x{i}]', length + ctx.frames[i] - ov
    end = ctx.total_frames
    if acc is None:
        parts.append(f'color=c=black:s={ctx.w}x{ctx.h}:r={FPS}:d={end / FPS:.5f},{tb}[base0]')
        acc, length = '[base0]', end
    tail = []
    if indices and indices[-1] == len(ctx.items) - 1 and end - t0 > length:
        tail.append(f'tpad=stop={end - t0 - length}:stop_mode=add:color=black')
    tail.append(f'setpts=(N+{t0})/{FPS}/TB')
    parts.append(f'{acc}{",".join(tail)}[base]')
    base = '[base]'

    for n, item in enumerate(ctx.tl['tracks']['overlay']):
        length_s = item['out'] - item['in']
        src = T.media_path(item['file'], ('video', 'image'))
        if T.media_info(item['file'], ('video', 'image')).get('image'):
            k = add_input('-loop', '1', '-framerate', FPS, '-t', f'{length_s:.3f}', '-i', src)
        else:
            k = add_input('-ss', item['in'], '-t', f'{length_s:.3f}', '-i', src)
        parts += _overlay_parts(ctx, n, item, k, base, f'[c{n}]')
        base = f'[c{n}]'

    final = []
    if ctx.style['overlay'] == 'grain':
        final.append('noise=alls=11:allf=t+u:all_seed=11,vignette=PI/6')
    png = _treatment_png(ctx, work)
    if png:
        k = add_input('-i', png)
        parts.append(f'{base}[{k}:v]overlay=0:0:format=yuv420:eof_action=repeat[tr]')
        base = '[tr]'
    if ctx.brand and ctx.brand['logo']:
        k = add_input('-i', ctx.brand['logo'])
        lw = int(ctx.w * (.15 if ctx.portrait else .09)) // 2 * 2
        pos = ctx.brand['logo_position']
        x = f'{int(ctx.w * .07)}' if pos.endswith('l') else f'W-w-{int(ctx.w * .07)}'
        y = f'{int(ctx.h * .055)}' if pos.startswith('t') else f'{int(ctx.h * (.78 if ctx.portrait else .92))}-h'
        parts.append(f'[{k}:v]scale={lw}:-2,format=rgba,colorchannelmixer=aa=0.92[logo]')
        parts.append(f'{base}[logo]overlay=x={x}:y={y}:format=yuv420:eof_action=repeat[lg]')
        base = '[lg]'
    if with_text and (ctx.tl['tracks']['text'] or ctx.tl['tracks']['captions']):
        (Path(work) / 'subs.ass').write_text(subtitles.build_ass(ctx.tl, ctx.w, ctx.h, ctx.brand), encoding='utf-8')
        _copy_fonts(ctx, work)
        final.append('ass=subs.ass:fontsdir=fonts')
    final.append('format=yuv420p')
    parts.append(base + ','.join(final) + '[vout]')
    return inputs, parts


# --------------------------------------------------------------------------- stage 2: sound

def _mix_audio(ctx, work, paths):
    """Mix all sound to work/mix.wav (48 kHz stereo float), exactly total_frames long."""
    inputs, parts = [], []
    count = 0

    def add_input(*args):
        nonlocal count
        inputs.extend(args)
        count += 1
        return count - 1

    total = ctx.total_frames * SPF
    fmt = 'aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo'
    am = ctx.tl['audio_master']
    design = am.get('design')
    acc = None
    offsets = not design and any(it.get('lead') or it.get('tail') for it in ctx.items)
    for i in range(len(ctx.items) if not design and not offsets else 0):
        k = add_input('-i', paths[i])
        parts.append(f'[{k}:a]{fmt},apad,atrim=end_sample={ctx.frames[i] * SPF},asetpts=N/SR/TB[a{i}]')
        if acc is None:
            acc = f'[a{i}]'
            continue
        ov = ctx.overlaps[i]
        join = f'acrossfade=ns={ov * SPF}:c1=tri:c2=tri' if ov else 'concat=n=2:v=0:a=1'
        parts.append(f'{acc}[a{i}]{join}[ax{i}]')
        acc = f'[ax{i}]'

    speech, music, effects = [], [], []
    if acc:
        parts.append(f'{acc}apad,atrim=end_sample={total}[v1]')
        speech.append('[v1]')

    has_music = any(a.get('role', 'music') == 'music' and not a.get('mute') and a.get('volume', .3) > 0
                    for a in ctx.tl['tracks']['audio'])

    def place(label, k, start, volume, length, fade_in=0.0, fade_out=0.0):
        chain = [f'[{k}:a:0]asetpts=PTS-STARTPTS', fmt, f'atrim=duration={length:.3f}', f'volume={volume}']
        if fade_in > 0:
            chain.append(f'afade=t=in:st=0:d={min(fade_in, length):.3f}')
        if fade_out > 0:
            chain.append(f'afade=t=out:st={max(0, length - fade_out):.3f}:d={min(fade_out, length):.3f}')
        chain += [f'adelay={round(start * 1000)}:all=1', 'apad', f'atrim=end_sample={total}']
        parts.append(chain[0] + ',' + ','.join(chain[1:]) + label)
        return label

    if design:
        # Source sound is re-read with a handle on both sides, so neighbouring clips crossfade at every
        # cut without moving it; it sits lower under the synthesized bed or the user's music.
        fade = design.get('crossfade', 0.04)
        under = 10 ** (-design.get('duck_db', 8) / 20) if design.get('bed') or has_music else 1.0
        for i, item in enumerate(ctx.items):
            meta = T.media_info(item['file'])
            if not meta.get('audio') or item.get('mute') or item.get('volume', 1.0) <= 0:
                continue
            ramp = item.get('ramp')
            speed = (ramp['from'] + ramp['to']) / 2 if ramp else item.get('speed', 1.0)
            start, seconds = ctx.starts[i] / FPS, ctx.frames[i] / FPS
            a = max(0.0, item['in'] - fade / 2 * speed)
            lead = min(start, (item['in'] - a) / speed)
            a = item['in'] - lead * speed
            length = lead + seconds + fade / 2
            k = add_input('-ss', round(a, 4), '-t', f'{length * speed:.4f}', '-i', T.media_path(item['file']))
            chain = [f'[{k}:a:0]asetpts=PTS-STARTPTS', fmt, *_atempo(speed), 'apad', f'atrim=duration={length:.4f}',
                     f"volume={item.get('volume', 1.0) * under:.4f}"]
            if fade > 0:
                chain += [f'afade=t=in:st=0:d={fade:.3f}', f'afade=t=out:st={length - fade:.4f}:d={fade:.3f}']
            chain += [f'adelay={round((start - lead) * 1000)}:all=1', 'apad', f'atrim=end_sample={total}']
            parts.append(chain[0] + ',' + ','.join(chain[1:]) + f'[src{i}]')
            speech.append(f'[src{i}]')

    if offsets:
        # J/L cuts: every sound boundary moves by the tail of the clip before it minus the lead of the clip after
        # it. Sound is re-read from the sources, because cached segments end with their picture.
        n = len(ctx.items)
        shift = [0.0] * (n + 1)
        for i in range(1, n):
            shift[i] = ctx.items[i - 1].get('tail', 0) - ctx.items[i].get('lead', 0)
        for i, item in enumerate(ctx.items):
            meta = T.media_info(item['file'])
            if (not meta.get('audio') or item.get('mute') or item.get('ramp') or item.get('freeze')
                    or item.get('volume', 1.0) <= 0):
                continue
            speed = item.get('speed', 1.0)
            picture = ctx.starts[i] / FPS
            start = max(0.0, picture + shift[i], picture - item['in'] / speed)
            end = min(picture + ctx.frames[i] / FPS + shift[i + 1], picture + (meta['duration'] - item['in']) / speed)
            length = end - start
            if length < 0.02:
                continue
            k = add_input('-ss', f"{item['in'] + (start - picture) * speed:.4f}", '-t', f'{length * speed:.4f}',
                          '-i', T.media_path(item['file']))
            fade_in = ctx.overlaps[i] / FPS or 0.01
            fade_out = (ctx.overlaps[i + 1] / FPS if i + 1 < n else 0) or 0.01
            chain = [f'[{k}:a:0]asetpts=PTS-STARTPTS', fmt, *_atempo(speed), 'apad', f'atrim=duration={length:.4f}',
                     f"volume={item.get('volume', 1.0)}", f'afade=t=in:st=0:d={min(fade_in, length / 2):.4f}',
                     f'afade=t=out:st={length - min(fade_out, length / 2):.4f}:d={min(fade_out, length / 2):.4f}',
                     f'adelay={round(start * 1000)}:all=1', 'apad', f'atrim=end_sample={total}']
            parts.append(chain[0] + ',' + ','.join(chain[1:]) + f'[jl{i}]')
            speech.append(f'[jl{i}]')

    for n, item in enumerate(ctx.tl['tracks']['overlay']):
        if item.get('volume', 0) <= 0 or item.get('mute'):
            continue
        meta = T.media_info(item['file'], ('video', 'image'))
        if not meta.get('audio'):
            continue
        length = item['out'] - item['in']
        k = add_input('-ss', item['in'], '-t', f'{length:.3f}', '-i', T.media_path(item['file']))
        speech.append(place(f'[o{n}]', k, item['start'], item['volume'], length, .05, .05))
    for n, item in enumerate(ctx.tl['tracks']['audio']):
        if item.get('mute') or item.get('volume', .3) <= 0:
            continue
        if not T.media_info(item['file'], ('audio', 'video')).get('audio'):
            continue
        length = item['out'] - item['in']
        k = add_input('-ss', item['in'], '-t', f'{length:.3f}', '-i', T.media_path(item['file'], ('audio', 'video')))
        role = item.get('role', 'music')
        label = place(f'[m{n}]', k, item['start'], item.get('volume', .3), length,
                      item.get('fade_in', 0), item.get('fade_out', 0))
        {'music': music, 'voiceover': speech, 'sfx': effects}[role].append(label)

    def mix(labels, out):
        if len(labels) == 1:
            parts.append(f'{labels[0]}anull{out}')
        else:
            parts.append(''.join(labels) + f'amix=inputs={len(labels)}:duration=longest:normalize=0{out}')
        return out

    master_in = []
    if speech:
        bus = mix(speech, '[speech]')
        if am.get('denoise'):
            parts.append(f'{bus}afftdn=nr=12:nf=-35[clean]')
            bus = '[clean]'
        if am.get('voice'):
            # Rumble out, noise down, less boom, more presence, softened sibilance, evened level.
            parts.append(f'{bus}highpass=f=85,afftdn=nr=8:nf=-42,equalizer=f=260:t=q:w=1:g=-2.5,'
                         'equalizer=f=3200:t=q:w=1:g=3,deesser=i=0.3,'
                         'acompressor=threshold=0.1:ratio=3:attack=8:release=160:makeup=1.6[voice]')
            bus = '[voice]'
        master_in.append(bus)
    if music:
        bus = mix(music, '[music]')
        if am.get('duck') and master_in and not design:
            parts.append(f'{master_in[0]}asplit=2[spk][key]')
            parts.append(f'{bus}[key]sidechaincompress=threshold=0.025:ratio=8:attack=15:release=350[ducked]')
            master_in[0], bus = '[spk]', '[ducked]'
        master_in.append(bus)
    master_in += effects
    if design:
        cuts = [s / FPS for s in ctx.starts]
        whoosh = [ctx.starts[i] / FPS for i, it in enumerate(ctx.items) if it['id'] in design.get('whoosh', [])]
        chains, labels = sound.parts(design, cuts, whoosh, total, design.get('bed') and not has_music)
        parts += chains
        master_in += labels
    if not master_in:
        parts.append(f'anullsrc=r=48000:cl=stereo,atrim=end_sample={total}[silent]')
        master_in = ['[silent]']
    bus = mix(master_in, '[sum]')
    parts.append(f'{bus}highpass=f=70,acompressor=threshold=0.125:ratio=2.5:attack=15:release=200,'
                 f'apad,atrim=end_sample={total}[aout]')
    out = Path(work) / 'mix.wav'
    _ffmpeg([*inputs, *_graph(work, 'audio.txt', parts), '-map', '[aout]', '-c:a', 'pcm_f32le', out],
            cancel_event=ctx.cancel)
    return out


def _measure_loudness(path, cancel_event=None):
    """(integrated LUFS, true peak dBTP) via ebur128; (None, None) for silence."""
    text = _ffmpeg(['-i', path, '-vn', '-af', 'ebur128=peak=true:framelog=quiet', '-f', 'null', '-'],
                   cancel_event=cancel_event, level='info')
    summary = text[text.rfind('Summary:'):]
    i = re.search(r'\bI:\s+(-?[\d.]+|-inf) LUFS', summary)
    p = re.search(r'Peak:\s+(-?[\d.]+|-inf) dBFS', summary)
    value = lambda m: None if not m or m.group(1) == '-inf' else float(m.group(1))
    loud, peak = value(i), value(p)
    if loud is None or loud <= -69.9:
        return None, peak
    return loud, peak


def _limiter(ceiling_db):
    """4x oversampled peak limiter, so inter-sample peaks are caught too."""
    return (f'aresample=192000,alimiter=limit={10 ** (ceiling_db / 20):.4f}:attack=2:release=60:level=false,'
            'aresample=48000')


def _enforce_true_peak(ctx, work, path, master):
    """Lossy encoding can raise peaks above the master's. Re-encode only the audio until the file is safe."""
    ceiling = PEAK_CEILING
    for attempt in range(3):
        _, peak = _measure_loudness(path, ctx.cancel)
        if peak is None or peak <= PEAK_LIMIT:
            return
        ceiling -= peak - PEAK_LIMIT + 0.3
        limited = Path(work) / f'peak{attempt}.wav'
        _ffmpeg(['-i', master, '-af', _limiter(ceiling), '-c:a', 'pcm_f32le', limited], cancel_event=ctx.cancel)
        fixed = _atomic(path)
        try:
            _ffmpeg(['-i', path, '-i', limited, '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
                     '-ar', '48000', '-ac', '2', '-t', f'{ctx.total:.5f}', '-movflags', '+faststart', fixed],
                    cancel_event=ctx.cancel)
            os.replace(fixed, path)
        finally:
            fixed.unlink(missing_ok=True)


def _master_audio(ctx, work, mix):
    """Two-pass loudnorm of mix.wav.  Returns (master wav, info)."""
    target = float(ctx.tl['audio_master'].get('target_lufs', -14.0))
    total = ctx.total_frames * SPF
    base = f'loudnorm=I={target}:TP=-1.5'
    text = _ffmpeg(['-i', mix, '-af', base + ':LRA=11:print_format=json', '-f', 'null', '-'],
                   cancel_event=ctx.cancel, level='info')
    data = json.loads(text[text.rfind('{'):text.rfind('}') + 1])
    measured = float(data['input_i'])
    if not math.isfinite(measured) or measured <= -69:
        return mix, {'silent': True, 'target': target}
    lra = max(11.0, min(50.0, float(data['input_lra']) + 1))
    second = (f"{base}:LRA={lra}:measured_I={data['input_i']}:measured_TP={data['input_tp']}:"
              f"measured_LRA={data['input_lra']}:measured_thresh={data['input_thresh']}:"
              f"offset={data['target_offset']}:linear=true")
    out = Path(work) / 'master.wav'
    _ffmpeg(['-i', mix, '-af', f'{second},{_limiter(PEAK_CEILING)},apad,atrim=end_sample={total}',
             '-c:a', 'pcm_f32le', out],
            cancel_event=ctx.cancel)
    loud, peak = _measure_loudness(out, ctx.cancel)
    # Correct what loudnorm could not reach (very short or very dynamic material).
    for attempt in range(2):
        if loud is None or (abs(loud - target) <= 0.7 and (peak is None or peak <= -0.9)):
            break
        fixed = Path(work) / f'fixed{attempt}.wav'
        _ffmpeg(['-i', out, '-af', f'volume={target - loud:.2f}dB,{_limiter(PEAK_CEILING - 0.2)},'
                                   f'apad,atrim=end_sample={total}', '-c:a', 'pcm_f32le', fixed],
                cancel_event=ctx.cancel)
        out = fixed
        loud, peak = _measure_loudness(out, ctx.cancel)
    return out, {'silent': False, 'target': target, 'input_lufs': measured, 'output_lufs': loud, 'true_peak': peak}


# --------------------------------------------------------------------------- QA

def _probe_streams(path):
    r = json.loads(e.run(['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', path]).stdout)
    v = next((s for s in r['streams'] if s['codec_type'] == 'video'), {})
    a = next((s for s in r['streams'] if s['codec_type'] == 'audio'), None)
    return v, a, float(r['format']['duration'])


def qa(path, tl, size=None, cancel_event=None):
    """Measure a rendered file against its timeline.

    ``size`` overrides the expected (w, h); otherwise full or half format size is accepted.
    """
    v, a, length = _probe_streams(path)
    checks = {}

    def check(name, ok, value, critical=False, warning=False, note=''):
        checks[name] = {'pass': bool(ok), 'value': value, 'critical': critical, 'warning': warning}
        if note:
            checks[name]['note'] = note

    w, h = T.FORMATS[tl['format']]
    allowed = [tuple(size)] if size else [(w, h), (w // 2 // 2 * 2, h // 2 // 2 * 2)]
    check('resolution', (v.get('width'), v.get('height')) in allowed, [v.get('width'), v.get('height')], critical=True)
    check('codec', v.get('codec_name') == 'h264' and v.get('pix_fmt') == 'yuv420p',
          f"{v.get('codec_name')}/{v.get('pix_fmt')}", critical=True)
    check('fps', v.get('r_frame_rate') == '30/1', v.get('r_frame_rate'))
    expected = T.duration(tl)
    check('duration', abs(length - expected) <= 0.15, round(length, 3), critical=True, note=f'expected {expected}')
    check('audio', bool(a) and a.get('codec_name') == 'aac' and a.get('sample_rate') == '48000' and a.get('channels') == 2,
          a and f"{a.get('codec_name')} {a.get('sample_rate')} {a.get('channels')}ch", critical=True)
    target = float(tl['audio_master'].get('target_lufs', -14.0))
    loud, peak = _measure_loudness(path, cancel_event) if a else (None, None)
    if loud is None:
        check('loudness', True, None, warning=True, note='silent: loudness not applicable')
    else:
        check('loudness', abs(loud - target) <= 1.5, loud, note=f'target {target} LUFS')
    check('true_peak', peak is None or peak <= -0.5, peak)
    text = _ffmpeg(['-i', path, '-an', '-vf', 'blackdetect=d=0.5:pix_th=0.08,freezedetect=n=-60dB:d=2', '-f', 'null', '-'],
                   cancel_event=cancel_event, level='info')
    black = [[float(x), float(y)] for x, y in re.findall(r'black_start:([\d.]+) black_end:([\d.]+)', text)]
    check('black_frames', not black, black, warning=True)
    freeze = [float(x) for x in re.findall(r'freeze_start: ([\d.]+)', text)]
    check('freeze', not freeze, freeze, warning=True, note='still sources freeze by nature')
    pages = subtitles.caption_pages(tl, v.get('width') or w, v.get('height') or h) if tl['tracks']['captions'] else []
    lines = max((len(p['lines']) for p in pages), default=0)
    inside = all(p['end'] <= length + 0.1 for p in pages)
    check('captions', lines <= 2 and inside, {'pages': len(pages), 'max_lines': lines, 'within_duration': inside})
    overall = all(c['pass'] for c in checks.values() if not c['warning'])
    return {'checks': checks, 'pass': overall, 'duration': round(length, 3), 'lufs': loud, 'true_peak': peak}


# --------------------------------------------------------------------------- public API

def _atomic(path):
    return path.with_name(f'.{path.stem}.{os.getpid()}.{threading.get_ident()}{path.suffix}')


def _still(ctx, paths, t, out, ass_path=None, with_text=True):
    """Write the composite frame at time t to ``out`` (JPEG)."""
    frame = max(0, min(ctx.total_frames - 1, int(t * FPS + 1e-6)))
    indices = [i for i in range(len(ctx.items)) if ctx.starts[i] <= frame < ctx.starts[i] + ctx.frames[i]]
    if not indices and ctx.items:
        indices = [len(ctx.items) - 1]  # black tail after the last clip
    missing = [i for i in indices if i not in paths]
    if missing:
        paths.update(_build_segments(ctx, missing, emit=False))
    with tempfile.TemporaryDirectory(dir=ctx.dir, prefix='work-') as work:
        inputs, parts = _video_graph(ctx, work, paths, indices, with_text=with_text)
        extra = f'trim=start_frame={frame - (ctx.starts[indices[0]] if indices else 0)}'
        if ass_path:
            shutil.copyfile(ass_path, Path(work) / 'cover.ass')
            _copy_fonts(ctx, work)
            extra += ',ass=cover.ass:fontsdir=fonts'
        parts.append(f'[vout]{extra}[still]')
        tmp = _atomic(out)
        try:
            _ffmpeg([*inputs, *_graph(work, 'still.txt', parts), '-map', '[still]', '-frames:v', '1', '-q:v', '2',
                     '-update', '1', tmp], cwd=work, cancel_event=ctx.cancel)
            os.replace(tmp, out)
        finally:
            tmp.unlink(missing_ok=True)


def render_frame(job, t, quality='preview', *, cancel_event=None, _size=None):
    """Accurate JPEG still of the composite at time ``t`` -> projects/<job>/frames/<t>.jpg."""
    tl = T.load(job)
    ctx = _Ctx(job, tl, quality, 'cpu', cancel_event, _size)
    t = float(t)
    if not math.isfinite(t):
        raise ValueError('Time must be finite')
    t = max(0.0, min(t, (ctx.total_frames - 1) / FPS))
    folder = ctx.dir / 'frames'
    folder.mkdir(exist_ok=True)
    out = folder / f'{t:.3f}.jpg'
    _still(ctx, {}, t, out)
    return out


def render_timeline(job, quality='preview', encoder='auto', cancel_event=None, *, _size=None):
    """Render the job's timeline.

    Returns {'output', 'cover', 'artifacts', 'qa'} (file names inside output/).
    Raises Cancelled, QAError, or RuntimeError when FFmpeg fails.
    """
    tl = T.load(job)
    ctx = _Ctx(job, tl, quality, encoder, cancel_event, _size)
    last = [-10]
    lock = threading.Lock()

    def progress(pct, stage):
        with lock:
            pct = int(min(100, pct))
            if pct >= last[0] + 3 or (pct == 100 and last[0] != 100):
                last[0] = pct
                ctx.event('renderer', 'render.progress', progress=pct, stage=stage, message=f'{stage} {pct}%')

    ctx.event('renderer', 'render.started', progress=0, quality=quality, encoder=ctx.encoder,
              segments=len(ctx.items), message=f'Rendering {quality} with {ctx.encoder}')
    out_dir = e.OUTPUT
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f'{job}.mp4' if quality == 'full' else f'{job}.preview.mp4'
    final = out_dir / name
    paths = _build_segments(ctx, list(range(len(ctx.items))), progress=lambda f: progress(f * 55, 'segments'))
    _check(cancel_event)

    tracks = tl['tracks']
    with tempfile.TemporaryDirectory(dir=ctx.dir, prefix='work-') as work:
        mix = _mix_audio(ctx, work, paths)
        master, loudness = _master_audio(ctx, work, mix)
        ctx.event('audio', 'audio.mixed', loudness=loudness,
                  message='Silent mix' if loudness['silent'] else f"Mixed to {loudness['output_lufs']} LUFS")
        progress(65, 'audio')
        inputs, parts = _video_graph(ctx, work, paths, list(range(len(ctx.items))))
        if tracks['text']:
            ctx.event('motion', 'text.built', count=len(tracks['text']), message=f"{len(tracks['text'])} title(s)")
        if tracks['captions']:
            ctx.event('captions', 'captions.built', count=len(tracks['captions']),
                      message=f"{len(tracks['captions'])} caption(s)")
        parts.append(f'[vout]null{encoders.filter_suffix(ctx.encoder)}[enc]')
        audio_index = sum(1 for x in inputs if x == '-i')
        ctx.event('renderer', 'export.started', message='Compositing and encoding')
        tmp = _atomic(final)
        try:
            _ffmpeg([*encoders.global_args(ctx.encoder), *inputs, '-i', master, *_graph(work, 'video.txt', parts),
                     '-map', '[enc]', '-map', f'{audio_index}:a', *encoders.video_args(ctx.encoder, quality),
                     '-r', FPS, '-frames:v', ctx.total_frames, '-c:a', 'aac', '-b:a', '192k', '-ar', '48000',
                     '-ac', '2', '-t', f'{ctx.total:.5f}', '-movflags', '+faststart', tmp],
                    cwd=work, cancel_event=cancel_event, seconds=ctx.total,
                    progress=lambda f: progress(65 + f * 30, 'composite'))
            _enforce_true_peak(ctx, work, tmp, master)
            os.replace(tmp, final)
        finally:
            tmp.unlink(missing_ok=True)

        _check(cancel_event)
        cover = out_dir / f'{job}.jpg'
        meta = tl['meta']
        at = meta.get('cover_time')
        at = 0.5 if at is None else float(at)
        at = max(0.0, min(at, ctx.total - 1 / FPS))
        if meta.get('cover_text'):
            ass = Path(work) / 'cover-src.ass'
            ass.write_text(subtitles.build_cover_ass(tl, ctx.w, ctx.h, ctx.brand), encoding='utf-8')
            _still(ctx, paths, at, cover, ass_path=ass, with_text=False)
        else:
            tmp = _atomic(cover)
            _ffmpeg(['-ss', f'{at:.3f}', '-i', final, '-frames:v', '1', '-q:v', '2', '-update', '1', tmp],
                    cancel_event=cancel_event)
            os.replace(tmp, cover)

    from .exports import export_timeline_package
    artifacts = [name, cover.name] + export_timeline_package(tl, job, out_dir, e.INPUT)
    ass = out_dir / f'{job}.ass'
    if tracks['captions'] or tracks['text']:
        ass.write_text(subtitles.build_ass(tl, ctx.w, ctx.h, ctx.brand), encoding='utf-8')
        artifacts.append(ass.name)
    else:
        ass.unlink(missing_ok=True)

    progress(95, 'qa')
    report = qa(final, tl, size=(ctx.w, ctx.h), cancel_event=cancel_event)
    report.update({'quality': quality, 'encoder': ctx.encoder, 'file': name, 'time': time.time()})
    qa_path = out_dir / f'{job}.qa.json'
    qa_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    artifacts.append(qa_path.name)
    failed = [k for k, c in report['checks'].items() if not c['pass'] and not c['warning']]
    critical = [k for k in failed if report['checks'][k]['critical']]
    ctx.event('qa', 'export.verified' if not critical else 'export.rejected', output=name, qa=report,
              message='All checks passed' if not failed else 'Failed checks: ' + ', '.join(failed))
    if critical:
        raise QAError('Output QA failed: ' + ', '.join(critical))
    progress(100, 'done')
    ctx.event('renderer', 'complete', output=name, cover=cover.name, artifacts=artifacts, qa=report,
              message='Export ready')
    return {'output': name, 'cover': cover.name, 'artifacts': artifacts, 'qa': report}
