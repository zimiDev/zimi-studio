"""Motion mode: a poster-style kinetic-typography Reel made from text alone.

``plan_scenes`` turns lines of text into scenes, ``render_scene`` draws one scene with FFmpeg
(flat colour field, libass shapes and type, optional cut-out image, light grain, synthesized sound), and
``build`` renders all scenes into input/ and lays them on the timeline through ``timeline`` ops.
Everything is deterministic; no model writes or changes any text.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import engine as e
from . import render
from . import subtitles
from . import timeline as T
from .presets import STYLE_PRESETS

VERSION = 2
FPS = 30
STYLE = 'poster-motion'
BEAT_MIN, BEAT_MAX, BEAT_DEFAULT = 1.2, 4.0, 2.2
MAX_LINES, MAX_LINE, MAX_CTA, MAX_IMAGES = 14, 90, 60, 8
LANGUAGES = ('uz', 'en', 'ru')
SOUNDS = ('sfx', 'sfx+bed', 'none')
# Per scene, cycled: (background, text, shape)
PALETTES = {
    'red': (('E3311D', 'F1E9DA', '111111'), ('F1E9DA', '111111', 'E3311D'), ('111111', 'F1E9DA', 'E3311D')),
    'mono': (('111111', 'F2F2F2', '4A4A4A'), ('F2F2F2', '111111', 'BDBDBD'), ('2E2E2E', 'F2F2F2', '111111')),
    'cream': (('F1E9DA', '111111', 'E3311D'), ('E3311D', 'F1E9DA', '111111'), ('111111', 'F1E9DA', 'E3311D')),
}
FIELDS = ('lines', 'brief', 'cta', 'language', 'format', 'palette', 'beat', 'images', 'music', 'sound', 'quality')
_ARROW = re.compile(r'\s*(?:→|⟶|->|=>)\s*')
_HEX = re.compile(r'#[0-9a-fA-F]{6}')


def capabilities():
    return {'palettes': list(PALETTES), 'beat': {'min': BEAT_MIN, 'max': BEAT_MAX, 'default': BEAT_DEFAULT},
            'max_lines': MAX_LINES, 'max_line_chars': MAX_LINE, 'max_cta_chars': MAX_CTA, 'max_images': MAX_IMAGES,
            'style': STYLE, 'sounds': list(SOUNDS)}


# --------------------------------------------------------------------------- spec

def _clean(value, name, limit):
    if not isinstance(value, str):
        raise ValueError(f'{name} must be text')
    v = ' '.join(value.split())
    if len(v) > limit:
        raise ValueError(f'{name} is limited to {limit} characters')
    if any(ord(c) < 32 or 127 <= ord(c) < 160 for c in v):
        raise ValueError(f'{name} contains control characters')
    return v


def _media(name, kind):
    if not isinstance(name, str):
        raise ValueError(f'{kind} file name must be text')
    return T.media_path(name, (kind,)).name


def validate_spec(spec) -> dict:
    """Strictly validated, normalized copy of a motion spec. Raises ValueError."""
    if not isinstance(spec, dict):
        raise ValueError('Motion spec must be an object')
    unknown = sorted(str(k) for k in set(spec) - set(FIELDS))
    if unknown:
        raise ValueError('Unknown field(s): ' + ', '.join(unknown)[:100])
    lines = spec.get('lines')
    if lines is not None and not isinstance(lines, list):
        raise ValueError('lines must be a list of text')
    if not lines:
        brief = spec.get('brief')
        if not isinstance(brief, str) or not brief.strip():
            raise ValueError('Give lines, or a brief to split into lines')
        if len(brief) > 2000:
            raise ValueError('Brief is limited to 2000 characters')
        lines = [p for p in re.split(r'[\r\n]+|(?<=[.!?…])\s+', brief) if p.strip()]
    if len(lines) > MAX_LINES:
        raise ValueError(f'At most {MAX_LINES} lines')
    lines = [_clean(x, 'Line', MAX_LINE) for x in lines]
    if not all(lines):
        raise ValueError('Lines must not be empty')
    cta = _clean(spec.get('cta') or '', 'cta', MAX_CTA)
    language = spec.get('language') or 'uz'
    fmt = spec.get('format') or '9:16'
    quality = spec.get('quality') or 'preview'
    if language not in LANGUAGES:
        raise ValueError('language must be uz, en or ru')
    if not isinstance(fmt, str) or fmt not in T.FORMATS:
        raise ValueError('Unknown format')
    if quality not in ('preview', 'full'):
        raise ValueError('quality must be preview or full')
    palette = spec.get('palette') or 'red'
    if isinstance(palette, dict):
        if set(palette) != {'bg', 'ink', 'accent'} or not all(isinstance(v, str) and _HEX.fullmatch(v) for v in palette.values()):
            raise ValueError('A custom palette needs bg, ink and accent as #RRGGBB')
        palette = {k: palette[k].upper() for k in ('bg', 'ink', 'accent')}
    elif not isinstance(palette, str) or palette not in PALETTES:
        raise ValueError('palette must be one of: ' + ', '.join(PALETTES) + ', or {bg, ink, accent}')
    beat = spec.get('beat', BEAT_DEFAULT)
    beat = BEAT_DEFAULT if beat is None else beat
    if isinstance(beat, bool) or not isinstance(beat, (int, float)) or not BEAT_MIN <= beat <= BEAT_MAX:
        raise ValueError(f'beat must be {BEAT_MIN}–{BEAT_MAX} seconds')
    images = spec.get('images') or []
    if not isinstance(images, list) or len(images) > MAX_IMAGES:
        raise ValueError(f'images must be a list of at most {MAX_IMAGES} input file names')
    images = [_media(x, 'image') for x in images]
    music = _media(spec['music'], 'audio') if spec.get('music') else None
    sound = spec.get('sound') or 'sfx'
    if sound not in SOUNDS:
        raise ValueError('sound must be one of: ' + ', '.join(SOUNDS))
    return {'sound': sound, 'lines': lines, 'cta': cta, 'language': language, 'format': fmt, 'palette': palette,
            'beat': float(beat), 'images': images, 'music': music, 'quality': quality}


# --------------------------------------------------------------------------- planning

def _count_parts(text):
    """('A', 'B', rest) for "A → B", (None, 'N', rest) for a mainly-numeric line, else None."""
    parts = _ARROW.split(text.strip())
    if len(parts) == 2 and all(parts) and max(map(len, parts)) <= 24:
        return parts[0], parts[1].rstrip('.!'), ''
    digits = sum(c.isdigit() for c in text)
    if not digits or sum(c.isalpha() for c in text) > digits:
        return None
    m = re.search(r'\d+(?:[ .,]\d{3})*%?\+?', text)
    rest = (text[:m.start()] + ' ' + text[m.end():]).strip(' .!?,:;-–—')
    return None, m.group(0), rest


def _luminance(hex6):
    def lin(c):
        c = int(c, 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(hex6[0:2]) + 0.7152 * lin(hex6[2:4]) + 0.0722 * lin(hex6[4:6])


def _contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _schemes(palette):
    if isinstance(palette, str):
        return PALETTES[palette]
    colors = [palette[k].lstrip('#').upper() for k in ('bg', 'accent', 'ink')]
    out = []
    for bg in colors:
        others = list(colors)
        others.remove(bg)
        text, shape = sorted(others, key=lambda c: -_contrast(bg, c))
        if _contrast(bg, text) < 3:  # keep type legible whatever was chosen
            text = max(('FFFFFF', '111111'), key=lambda c: _contrast(bg, c))
        out.append((bg, text, shape))
    return tuple(out)


def plan_scenes(lines, cta='', images=(), beat=BEAT_DEFAULT, palette='red', sound='sfx') -> list:
    """Deterministic scene list. Images take over plain lines first; extra images get their own scene."""
    scenes = []
    for i, text in enumerate(lines):
        kind = 'slam' if i == 0 else 'count' if _count_parts(text) else 'burst' if text.rstrip().endswith('!') else 'slam'
        scenes.append({'kind': kind, 'text': text})
    queue = list(images)
    for scene in scenes[1:]:
        if queue and scene['kind'] == 'slam':
            scene.update(kind='image', image=queue.pop(0))
    at = 1
    for name in queue:
        scenes.insert(at, {'kind': 'image', 'text': '', 'image': name})
        at = min(len(scenes), at + 2)
    if cta:
        scenes.append({'kind': 'cta', 'text': cta})
    schemes = _schemes(palette)
    total = len(scenes)
    for i, scene in enumerate(scenes):
        bg, ink, accent = schemes[i % len(schemes)]
        seconds = beat * 1.5 if scene['kind'] == 'cta' else beat
        scene.update(bg=bg, ink=ink, accent=accent, duration=round(round(seconds * FPS) / FPS, 4),
                     kicker='' if scene['kind'] == 'cta' else f'{i + 1:02} / {total:02}',
                     sound=sound, sweep=i + 1 < total and scenes[i + 1]['kind'] == 'burst')
    return scenes


# --------------------------------------------------------------------------- type metrics

# Helvetica/Arial Bold advance widths (1/1000 em); Liberation Sans Narrow is 0.82 of these.
_WIDTHS = dict(zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ', (722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833,
                                                   722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611)))
_WIDTHS.update({c: 556 for c in '0123456789'})
_WIDTHS.update({' ': 278, "'": 278, '’': 278, '‘': 278, 'ʻ': 333, '.': 278, ',': 278, '!': 333, ':': 333, ';': 333,
                '?': 611, '-': 333, '(': 333, ')': 333, '/': 278, '"': 474, '%': 889, '+': 584, '→': 1000, '—': 1000})
_WIDE = set('ЖШЩЮМФЫЪ@W')


def _font():
    name = STYLE_PRESETS[STYLE]['font_family']
    if subtitles._installed(name):
        return name, 0.82
    return 'DejaVu Sans', 1.08


def _width(text, size):
    """Estimated pixel width of bold ``text`` at ASS font size ``size`` (cell height, ~1.12 em)."""
    units = sum(_WIDTHS.get(c, 940 if c in _WIDE else 720) for c in text)
    return units / 1000 * _font()[1] * size / 1.117


def _fit(text, box_w, box_h, max_size, pitch=0.9):
    """Largest size (and its lines) at which ``text`` fits the box."""
    words = text.split()
    size = int(max_size)
    while size > 12:
        lines = [' '.join(x) for x in _greedy(words, box_w, size)]
        if len(lines) * size * pitch <= box_h and all(_width(x, size) <= box_w for x in lines):
            return size, _balanced(words, box_w, size)
        size = int(size * 0.95)
    return size, [' '.join(x) for x in _greedy(words, box_w, size)]


def _balanced(words, box_w, size):
    """Fewest lines at this width, then the narrowest wrap that keeps that count."""
    lines = _greedy(words, box_w, size)
    low, high = 0.0, box_w
    for _ in range(14):
        mid = (low + high) / 2
        trial = _greedy(words, mid, size)
        if len(trial) <= len(lines) and all(_width(' '.join(x), size) <= mid for x in trial):
            high, lines = mid, trial
        else:
            low = mid
    return [' '.join(x) for x in lines]


def _fit_circle(text, radius, max_size, min_size, pitch=0.9):
    """Largest size and balanced lines that stay inside a circle, or None."""
    words, size = text.split(), int(max_size)
    while size >= min_size:
        lines = _balanced(words, radius * 1.84, size)
        ok = True
        for i, line in enumerate(lines):
            edge = abs(i - (len(lines) - 1) / 2) * size * pitch + size * 0.36     # farthest cap edge from centre
            ok = ok and edge < radius and _width(line, size) * 1.04 <= 1.84 * math.sqrt(radius ** 2 - edge ** 2)
        if ok:
            return size, lines
        size = int(size * 0.95)
    return None


def _greedy(words, box_w, size):
    lines = []
    for word in words:
        if lines and _width(' '.join(lines[-1] + [word]), size) <= box_w:
            lines[-1].append(word)
        else:
            lines.append([word])
    return lines


# --------------------------------------------------------------------------- ASS

def _c(hex6):
    return f'&H{hex6[4:6]}{hex6[2:4]}{hex6[0:2]}&'


def _circle(r):
    k = r * 0.5523
    p = lambda *v: ' '.join(str(round(x)) for x in v)
    d = 2 * r
    return (f'm {p(r, 0)} b {p(r + k, 0, d, r - k, d, r)} b {p(d, r + k, r + k, d, r, d)} '
            f'b {p(r - k, d, 0, r + k, 0, r)} b {p(0, r - k, r - k, 0, r, 0)}')


def _rect(w, h, radius=0):
    w, h, r = round(w), round(h), round(radius)
    if not r:
        return f'm 0 0 l {w} 0 {w} {h} 0 {h}'
    k = round(r * 0.45)
    return (f'm {r} 0 l {w - r} 0 b {w - k} 0 {w} {k} {w} {r} l {w} {h - r} b {w} {h - k} {w - k} {h} {w - r} {h} '
            f'l {r} {h} b {k} {h} 0 {h - k} 0 {h - r} l 0 {r} b 0 {k} {k} 0 {r} 0')


def _rays(radius, count=16):
    """Wedges around the centre of a 2r x 2r box. count is a multiple of 4, so the box stays centred."""
    out = []
    half = math.pi / count * 0.5
    for i in range(count):
        a = 2 * math.pi * i / count
        pts = [(radius, radius)] + [(radius + radius * math.cos(a + s * half), radius + radius * math.sin(a + s * half))
                                    for s in (-1, 1)]
        (x0, y0), (x1, y1), (x2, y2) = pts
        out.append(f'm {round(x0)} {round(y0)} l {round(x1)} {round(y1)} {round(x2)} {round(y2)}')
    return ' '.join(out)


class _Ass:
    def __init__(self, w, h, seconds):
        self.w, self.h, self.seconds, self.events = w, h, seconds, []
        self.ms = int(seconds * 1000)

    def add(self, tags, body, start=0.0, end=None, layer=0):
        end = self.seconds if end is None else end
        self.events.append(f'Dialogue: {layer},{subtitles.stamp(start)},{subtitles.stamp(end)},M,,0,0,0,,{{{tags}}}{body}')

    def shape(self, path, x, y, color, anim='', an=5, alpha=0, start=0.0, layer=0):
        self.add(f'\\an{an}\\pos({round(x)},{round(y)})\\bord0\\shad0\\1c{_c(color)}\\1a&H{alpha:02X}&{anim}\\p1',
                 path, start=start, layer=layer)

    def text(self, value, x, y, size, color, anim='', an=5, start=0.0, end=None, outline=None, layer=2):
        border = f'\\bord{max(2, round(size * .05))}\\3c{_c(outline)}' if outline else '\\bord0'
        self.add(f'\\an{an}\\pos({round(x)},{round(y)})\\fs{size}{border}\\shad0\\1c{_c(color)}{anim}',
                 subtitles.escape(value), start=start, end=end, layer=layer)

    def document(self):
        return '\n'.join([
            '[Script Info]', 'ScriptType: v4.00+', f'PlayResX: {self.w}', f'PlayResY: {self.h}', 'WrapStyle: 2',
            'ScaledBorderAndShadow: yes', '', '[V4+ Styles]',
            'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, '
            'Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, '
            'MarginR, MarginV, Encoding',
            f'Style: M,{_font()[0]},60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1',
            '', '[Events]', 'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text',
            *self.events, ''])


def _pop(ms, delay=0):
    """Grow from nothing with an overshoot, then keep breathing."""
    return (f'\\fscx0\\fscy0\\t({delay},{delay + 220},\\fscx112\\fscy112)\\t({delay + 220},{delay + 330},\\fscx100\\fscy100)'
            f'\\t({delay + 330},{ms},\\fscx106\\fscy106)')


def _slam(ms, scale=175):
    return (f'\\fscx{scale}\\fscy{scale}\\t(0,130,\\fscx100\\fscy100)\\t(130,{max(140, ms)},\\fscx104\\fscy104)')


def _block(ass, lines, size, cx, cy, color, delay=0.11, outline=None):
    pitch = size * 0.9
    top = cy - pitch * (len(lines) - 1) / 2
    for i, line in enumerate(lines):
        start = min(i * delay, ass.seconds * 0.3)
        ass.text(line.upper(), cx, top + i * pitch, size, color, _slam(int((ass.seconds - start) * 1000)),
                 start=start, outline=outline)


def _zones(w, h):
    safe = STYLE_PRESETS[STYLE]['safe_area']
    return int(w * safe['side']), int(h * safe['top']), int(h * (1 - safe['bottom']))


def _count_plan(scene):
    """(values shown, remaining words, start time of each value) of a count scene."""
    start, end, rest = _count_parts(scene['text'])
    if start is None:
        digits = re.sub(r'\D', '', end)
        plain = end == digits and int(digits) > 3       # plain integer: count up to it
        values = [str(int(digits) - k) for k in (3, 2, 1, 0)] if plain else [end]
    else:
        values = [start, end]
    seconds = scene['duration']
    step = seconds * 0.5 / (len(values) - 1) if len(values) > 2 else seconds * 0.45
    return values, rest, [i * step for i in range(len(values))]


# --------------------------------------------------------------------------- sound

WHOOSH_SECONDS = 0.34
WHOOSH_SHAPE = 'highpass=f=500,lowpass=f=3500'
WHOOSH_ENVELOPE = '1.1*pow(sin(PI*u/0.34),2)'


def kick_expr(gain):
    """Low pitched-down thump; ``u`` is seconds since its start."""
    return f'{gain}*exp(-u*11)*sin(2*PI*(55*u+3*(1-exp(-u*30))))'


def sweep_exprs(length):
    """(rising tone, rising noise envelope) of ``length`` seconds in ``u``."""
    return (f'0.22*pow(u/{length:.3f},2)*sin(2*PI*(220*u+{700 / length:.1f}*u*u))',
            f'0.7*pow(u/{length:.3f},3)')


def _sound_graph(scene, seconds):
    """Filter chains producing [a]: original effects (and optional beat) synthesized from sines and noise.

    Times follow the picture: hit on the cut, whoosh while the circle grows, a tick per digit change,
    a pop with the CTA box, a rising sweep at the end of the scene that precedes a burst.
    """
    def at(start, length, body):     # body uses u = seconds since start
        return f'between(t,{start:.3f},{start + length:.3f})*' + body.replace('u', f'(t-{start:.3f})')

    def kick(start, gain):
        return at(start, 0.35, kick_expr(gain))

    tones = [kick(0, 0.7)]
    noises = []                      # (filter, envelope)
    if scene['kind'] == 'cta':
        tones.append(at(0.08, 0.2, '0.42*exp(-u*22)*sin(2*PI*(330*u+1500*u*u))'))
    else:
        noises.append((WHOOSH_SHAPE, at(0.02, WHOOSH_SECONDS, WHOOSH_ENVELOPE)))
    if scene['kind'] == 'count':
        for t in _count_plan(scene)[2][1:]:
            tones.append(at(t, 0.08, '0.45*exp(-u*60)*sin(2*PI*1750*u)'))
    if scene.get('sweep'):
        length = min(0.7, seconds * 0.5)
        start = seconds - length
        tone, noise = sweep_exprs(length)
        tones.append(at(start, length, tone))
        noises.append(('highpass=f=1800', at(start, length, noise)))
    if scene.get('sound') == 'sfx+bed':
        step = seconds / 4
        for i, note in enumerate((110.0, 110.0, 164.81, 130.81)):
            tones.append(at(i * step, step * 0.9, f'0.16*min(1,u*80)*exp(-u*5)*(sin(2*PI*{note}*u)+0.4*sin(4*PI*{note}*u))'))
            if i:
                tones.append(kick(i * step, 0.3 if i == 2 else 0.18))
    parts = [f"aevalsrc=exprs='{'+'.join(tones)}':s=48000:d={seconds:.4f}[tone]"]
    for n, (shape, envelope) in enumerate(noises):
        parts.append(f"anoisesrc=r=48000:a=0.5:seed={11 + n}:d={seconds:.4f},{shape},asetnsamples=n=128,"
                     f"volume=volume='{envelope}':eval=frame[n{n}]")
    mixed = '[tone]' + ''.join(f'[n{n}]' for n in range(len(noises)))
    mix = f'amix=inputs={len(noises) + 1}:duration=first:normalize=0,' if noises else ''
    parts.append(f'{mixed}{mix}asoftclip=type=tanh,afade=t=out:st={seconds - 0.008:.4f}:d=0.008,'
                 f'aformat=sample_rates=48000:channel_layouts=stereo[a]')
    return parts


def _layers(scene, w, h, image_size=None):
    """(back document, front document, image box or None) for one scene."""
    seconds, kind = scene['duration'], scene['kind']
    back, front = _Ass(w, h, seconds), _Ass(w, h, seconds)
    ms = back.ms
    side, top, bottom = _zones(w, h)
    unit = min(w, h)
    bg, ink, accent = scene['bg'], scene['ink'], scene['accent']
    head = top + int(unit * 0.11)          # everything below the kicker
    box_w, box_h = (w - 2 * side) / 1.07, bottom - head
    cx, cy = w / 2, (head + bottom) / 2

    if scene.get('kicker'):
        size = int(unit * 0.06)
        front.text(scene['kicker'], side, top, size, ink, '\\fsp3', an=7, outline=bg)
        front.shape(_rect(unit * 0.13, unit * 0.012), side, top + size * 1.12, ink,
                    '\\fscx0\\t(0,260,\\fscx100)', an=7)

    radius = unit * 0.43
    ccy = cy - unit * 0.03                  # centre of the big circle and of the type on it

    if kind in ('slam', 'burst'):
        if kind == 'burst':
            rays = round(math.hypot(w, h) * 0.62)
            back.shape(_rays(rays), cx, ccy, accent, f'\\fscx60\\fscy60\\t(0,200,\\fscx100\\fscy100)\\frz0\\t(0,{ms},\\frz24)',
                       alpha=0x70)
        back.shape(_circle(radius), cx, ccy, accent, _pop(ms))
        if kind == 'slam' and ccy + radius * 1.06 < bottom + unit * 0.035:
            back.shape(_rect(w, unit * 0.022), 0, bottom + unit * 0.035, ink, f'\\fscx0\\t(80,{ms},\\fscx100)', an=7)
        fitted = _fit_circle(scene['text'].upper(), radius, unit * 0.30, unit * 0.07)
        size, lines = fitted or _fit(scene['text'].upper(), box_w, box_h, unit * 0.27)
        _block(front, lines, size, cx, ccy, ink, outline=None if fitted else bg)

    elif kind == 'count':
        values, rest, times = _count_plan(scene)
        back.shape(_circle(radius), cx, ccy, accent, _pop(ms))
        widest = max((v.upper() for v in values), key=lambda v: _width(v, 100))
        size = int(min(unit * 0.50, radius * 1.60 / max(1, _width(widest, 100)) * 100, box_h * 0.6))
        ny = ccy - unit * 0.04
        for i, value in enumerate(values):
            a = times[i]
            b = seconds if i == len(values) - 1 else times[i + 1]
            flip = int((b - a) * 1000)
            anim = '\\fscy0\\t(0,120,\\fscy112)\\t(120,200,\\fscy100)' if i else _slam(flip, 130)
            if i < len(values) - 1:
                anim += f'\\t({max(0, flip - 90)},{flip},\\fscy0)'
            front.text(value.upper(), cx, ny, size, ink, anim, start=a, end=b)
        bar_w, bar_h = radius * 1.2, unit * 0.03
        by = ny + size * 0.5 + bar_h
        back.shape(_rect(bar_w, bar_h, bar_h / 2), cx - bar_w / 2, by, ink, an=7, alpha=0xB0)
        back.shape(_rect(bar_w, bar_h, bar_h / 2), cx - bar_w / 2, by, ink,
                   f'\\fscx2\\t(0,{int(seconds * 550)},\\fscx100)', an=7, layer=1)
        if rest:
            top_y = by + bar_h * 2
            room = max(unit * 0.08, ccy + radius * 0.88 - top_y)
            sub, lines = _fit(rest.upper(), radius * 1.1, room, unit * 0.11)
            _block(front, lines, sub, cx, top_y + sub * 0.45 * len(lines), ink)

    elif kind == 'image':
        wide = w > h
        if wide:
            zone = (side, head, w / 2 - side, bottom - head)                     # x, y, width, height
            tx, ty, tw, th = w * 0.72, cy, (w / 2 - side) * 0.9, box_h
        else:
            text_h = (bottom - head) * 0.30 if scene['text'] else 0
            zone = (side, head, w - 2 * side, bottom - head - text_h)
            tx, ty, tw, th = cx, bottom - text_h / 2, box_w, text_h * 0.95
        zx, zy, zw, zh = zone
        icx, icy = zx + zw / 2, zy + zh / 2
        back.shape(_circle(min(zw, zh) * 0.48), icx, icy, accent, _pop(ms))
        iw, ih = image_size
        scale = min(zw / 1.05 / iw, zh / 1.05 / ih)
        image_box = (icx, icy, iw * scale, ih * scale)
        if scene['text']:
            size, lines = _fit(scene['text'].upper(), tw, th, unit * 0.18)
            _block(front, lines, size, tx, ty, ink)
        return back.document(), front.document(), image_box

    else:  # cta
        pad = unit * 0.06
        size, lines = _fit(scene['text'].upper(), box_w - 2 * pad, box_h * 0.55, unit * 0.15)
        pitch = size * 0.9
        bw = min(box_w, max(_width(x, size) for x in lines) + 2 * pad)
        bh = pitch * len(lines) + 2 * pad
        by = cy + unit * 0.05
        back.shape(_circle(unit * 0.13), cx, by - bh / 2 - unit * 0.17, accent, _pop(ms))
        arrow = unit * 0.07
        ay = by - bh / 2 - unit * 0.17
        hop = ''.join(f'\\t({t},{t + 200},\\fscy125)\\t({t + 200},{t + 400},\\fscy100)' for t in range(400, ms, 600))
        front.shape(f'm 0 0 l {round(arrow * 1.6)} 0 {round(arrow * .8)} {round(arrow)}', cx, ay, ink, hop)
        back.shape(_rect(bw, bh, unit * 0.055), cx, by, ink,
                   f'\\fscx30\\fscy30\\t(0,200,\\fscx105\\fscy105)\\t(200,300,\\fscx100\\fscy100)\\t(300,{ms},\\fscx103\\fscy103)',
                   layer=1)
        top_line = by - pitch * (len(lines) - 1) / 2
        for i, line in enumerate(lines):
            front.text(line.upper(), cx, top_line + i * pitch, size, bg,
                       f'\\fscx30\\fscy30\\t(0,200,\\fscx105\\fscy105)\\t(200,300,\\fscx100\\fscy100)')
    return back.document(), front.document(), None


# --------------------------------------------------------------------------- rendering

def render_scene(scene, fmt, out_path, threads=2, cancel_event=None, size=None) -> Path:
    """Draw one scene to an MP4 (30 fps, silent AAC). ``size`` overrides the format size (tests)."""
    w, h = size or T.FORMATS[fmt]
    out_path = Path(out_path)
    frames = round(scene['duration'] * FPS)
    seconds = frames / FPS
    image = scene.get('image')
    image_size = render._display_size(T.media_path(image, ('image',))) if image else None
    back, front, box = _layers(scene, w, h, image_size)
    tmp = out_path.with_name(f'.{out_path.stem}.{os.getpid()}.{threading.get_ident()}.mp4')
    with tempfile.TemporaryDirectory() as work:
        Path(work, 'back.ass').write_text(back, encoding='utf-8')
        Path(work, 'front.ass').write_text(front, encoding='utf-8')
        inputs = ['-f', 'lavfi', '-i', f"color=c=0x{scene['bg']}:s={w}x{h}:r={FPS}:d={seconds:.4f}",
                  '-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
        sound = scene.get('sound', 'none') != 'none'
        parts = ['[0:v]format=yuv420p,ass=back.ass[base]']
        base = '[base]'
        if image:
            inputs += ['-loop', '1', '-framerate', str(FPS), '-t', f'{seconds:.4f}', '-i',
                       str(T.media_path(image, ('image',)))]
            icx, icy, iw, ih = box
            grow = f'(if(lt(t,0.3),0.55+0.45*(1-pow(1-t/0.3,3)),1+0.04*(t-0.3)/{seconds:.3f}))'
            parts.append(f"[2:v]format=rgba,scale=w='max(2,trunc({iw:.1f}*{grow}/2)*2)':"
                         f"h='max(2,trunc({ih:.1f}*{grow}/2)*2)':eval=frame[cut]")
            parts.append(f"{base}[cut]overlay=x='{icx:.0f}-w/2':y='{icy:.0f}-h/2':eval=frame:format=yuv420:shortest=1[pic]")
            base = '[pic]'
        parts.append(f'{base}ass=front.ass,noise=alls=4:allf=t+u:all_seed=7,format=yuv420p[v]')
        if sound:
            parts += _sound_graph(scene, seconds)
        try:
            render._ffmpeg([*inputs, '-filter_complex', ';'.join(parts), '-map', '[v]', '-map', '[a]' if sound else '1:a',
                            '-frames:v', str(frames), '-r', str(FPS), '-t', f'{seconds:.4f}',
                            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p',
                            '-threads', str(threads), '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2',
                            '-movflags', '+faststart', str(tmp)], cwd=work, cancel_event=cancel_event)
            os.replace(tmp, out_path)
        finally:
            tmp.unlink(missing_ok=True)
    return out_path


def _clip_name(job, index, scene, fmt):
    data = {'v': VERSION, 'scene': scene, 'format': fmt, 'font': _font()[0]}
    if scene.get('image'):
        st = T.media_path(scene['image'], ('image',)).stat()
        data['source'] = [st.st_size, st.st_mtime_ns]
    key = hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()[:8]
    return f'motion-{job}-{index + 1:02}-{key}.mp4'


def build(job, spec, actor, cancel_event=None) -> dict:
    """Render the scenes and lay them on the job's timeline. Returns a summary."""
    spec = validate_spec(spec)
    prefix = f'motion-{job}-'
    if T.path(job).is_file():
        old = T.load(job)
        if any(not c['file'].startswith(prefix) for c in old['tracks']['video']):
            raise ValueError('V1 already holds other footage; motion mode needs an empty video track')
    else:
        old = None
    sound = 'sfx' if spec['music'] and spec['sound'] == 'sfx+bed' else spec['sound']   # never two beats at once
    scenes = plan_scenes(spec['lines'], spec['cta'], spec['images'], spec['beat'], spec['palette'], sound)
    fmt = spec['format']
    e.INPUT.mkdir(parents=True, exist_ok=True)
    names = [_clip_name(job, i, s, fmt) for i, s in enumerate(scenes)]
    cpus = os.cpu_count() or 2
    workers = max(1, min(3, cpus // 2, len(scenes)))
    done = 0

    def one(i):
        out = e.INPUT / names[i]
        if out.is_file() and out.stat().st_size:
            return True
        render_scene(scenes[i], fmt, out, threads=max(1, cpus // workers), cancel_event=cancel_event)
        return False

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one, i): i for i in range(len(scenes))}
        try:
            for future in as_completed(futures):
                i, cached = futures[future], future.result()
                done += 1
                e.event(job, 'motion', 'motion.scene', index=i, kind=scenes[i]['kind'],
                        progress=round(done / len(scenes) * 100), cached=cached,
                        message=f'Scene {i + 1}/{len(scenes)} ({scenes[i]["kind"]}) ' + ('reused' if cached else 'rendered'))
        except BaseException:
            for f in futures:
                f.cancel()
            raise

    board = {**actor, 'agent': actor.get('agent') or 'storyboard'}
    project = {'op': 'set_project', 'style': STYLE, 'format': fmt, 'language': spec['language']}
    if old is None:
        T.create(job, T.empty(job, fmt, STYLE, spec['language']), board)
    else:
        for item in old['tracks']['video'] + [a for a in old['tracks']['audio'] if a.get('role') == 'music']:
            T.apply_op(job, {'op': 'delete_item', 'id': item['id']}, board)
        T.apply_op(job, project, board)
    total = 0.0
    for scene, name in zip(scenes, names):
        T.apply_op(job, {'op': 'add_clip', 'file': name, 'in': 0, 'out': scene['duration']}, board)
        total += scene['duration']
    if spec['music']:
        length = math.floor(min(T.media_info(spec['music'], ('audio',))['duration'], total) * 1000) / 1000
        T.apply_op(job, {'op': 'add_audio', 'file': spec['music'], 'in': 0, 'out': length, 'start': 0,
                         'volume': 0.8, 'role': 'music', 'fade_in': 0.1, 'fade_out': 1.0}, board)
    meta = {'op': 'set_meta', 'cover_time': round(min(1.4, scenes[0]['duration'] * 0.8), 3)}
    if spec['cta']:
        meta['cta'] = spec['cta']
    tl, _ = T.apply_op(job, meta, board)
    return {'job': job, 'scenes': [{'index': i, 'kind': s['kind'], 'text': s['text'], 'file': n, 'duration': s['duration']}
                                   for i, (s, n) in enumerate(zip(scenes, names))],
            'duration': T.duration(tl), 'version': tl['version'], 'format': fmt}
