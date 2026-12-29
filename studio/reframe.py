"""Subject-following crop for story shots.

A colour, edge and motion heuristic on 96x54 frames, not face or object detection: warm and neutral
pixels count as a likely subject, green foliage and blue sky as background. It suits characters and
people against outdoor or plain scenery and can be wrong elsewhere. Cached per source next to the
analysis cache.
"""
from __future__ import annotations

import statistics
import subprocess

from . import analysis
from . import engine as e

VERSION = 4
GW, GH = 96, 54
FPS = 2.0
MAX_PAN = 0.10          # source widths per second
STATIC = 0.05           # targets that move less than this are held still
FIT_MISS = 0.4          # share of samples the path may lose before the shot is shown whole


def _weight(r, g, b):
    mx = max(r, g, b)
    mn = min(r, g, b)
    if mx < 55:
        return 0.05
    d = mx - mn
    s = d / mx
    if s < 0.22:                                   # white / grey subjects
        return 0.85 if mx < 235 else 0.45
    if mx == r:
        h = (60 * (g - b) / d) % 360
    elif mx == g:
        h = 120 + 60 * (b - r) / d
    else:
        h = 240 + 60 * (r - g) / d
    if h < 45 or h >= 300:                         # skin, fur, red, pink
        return 1.0
    if h < 58:
        return 0.55
    if h < 170:                                    # foliage
        return 0.0
    if h < 255:                                    # sky, water, blue shade
        return 0.0 if mx > 110 and s > 0.3 else 0.3
    return 0.5


def _columns(frame, prev):
    """96 column sums (0..999) of subject weight in one RGB frame."""
    it = iter(frame)
    px = list(zip(it, it, it))
    luma = [(r * 3 + g * 6 + b) // 10 for r, g, b in px]
    it = iter(prev)
    before = [(r * 3 + g * 6 + b) // 10 for r, g, b in zip(it, it, it)]
    cols, n = [0.0] * GW, len(px)
    for j, (r, g, b) in enumerate(px):
        x, y = j % GW, j // GW
        w = _weight(r, g, b)
        dx = abs(luma[j + 1] - luma[j]) if x < GW - 1 else 0
        dy = abs(luma[j + GW] - luma[j]) if j + GW < n else 0
        edge = min(1.0, (dx + dy) / 50)
        motion = min(1.0, abs(luma[j] - before[j]) / 40)
        cy = (y + 0.5) / GH
        if cy < 0.45 and luma[j] > 170 and edge < 0.15:          # pale smooth sky or cloud
            w *= 0.25
        if dx + dy > 18 and max(r, g, b) < 180 and max(r, g, b) - min(r, g, b) < 0.45 * max(r, g, b):
            w *= 0.35                                           # dull busy texture: bark, stones, soil
        cols[x] += (w * (0.7 + 0.3 * edge) + 0.25 * motion * w + 0.08 * motion) * (1 - 0.5 * abs(cy - 0.55))
    return [min(999, round(c * 999 / GH)) for c in cols]


def _cache(name):
    return e.CACHE / f'{analysis.media_key(name)}.subject.json'


def store(name, stream):
    """Measure and cache the subject track from raw 96x54 RGB frames read from ``stream``."""
    columns, prev = [], None
    while len(frame := stream.read(GW * GH * 3)) == GW * GH * 3:
        columns.append(_columns(frame, prev or frame))
        prev = frame
    data = {'version': VERSION, 'step': 1 / FPS, 'columns': columns}
    analysis._write_cache(_cache(name), data)
    return data


def track(name):
    """{'step', 'columns': [[96 ints] per sample]} for one video (cached; normally filled by ``analyze``)."""
    cache = _cache(name)
    data = analysis._read_cache(cache)
    if data and data.get('version') == VERSION:
        return data
    proc = subprocess.Popen(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(e.source(name)), '-an', '-sn', '-vf',
                             f'fps={FPS},scale={GW}:{GH}:flags=area,format=rgb24', '-f', 'rawvideo', 'pipe:1'],
                            stdout=subprocess.PIPE)
    try:
        data = store(name, proc.stdout)
        if proc.wait():
            cache.unlink(missing_ok=True)
            raise RuntimeError('FFmpeg subject analysis failed')
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    return data


def _window(cols, width, anchor=None):
    """(start column, mass) of the best ``width``-column window; prefers the centre, or ``anchor``."""
    best, value, mass = 0, -1.0, 0.0
    total = sum(cols[:width])
    for a in range(GW - width + 1):
        if a:
            total += cols[a + width - 1] - cols[a - 1]
        away = abs(a - anchor) / GW * 0.6 if anchor is not None else abs(a + width / 2 - GW / 2) / (GW / 2) * 0.1
        score = total * (1 - away)
        if score > value + 1e-9:
            best, value, mass = a, score, total
    return best, mass


def _centre(cols, a, width):
    part = cols[a:a + width]
    mass = sum(part)
    return (sum((a + i + 0.5) * v for i, v in enumerate(part)) / mass if mass else a + width / 2) / GW


def _samples(data, a, b):
    step, n = data['step'], len(data['columns'])
    if not n:
        return []
    first = min(n - 1, int(a / step + 0.999))
    last = max(first, min(n - 1, int(b / step + 1e-6)))
    return list(range(first, last + 1))


def presence(data, a, b, fraction):
    """(density, concentration) of the subject inside the best crop window of a source range."""
    width = max(1, min(GW, round(GW * fraction)))
    density, conc = [], []
    for i in _samples(data, a, b):
        cols = data['columns'][i]
        _, mass = _window(cols, width)
        density.append(mass / (width * 999 * 0.82))
        conc.append(mass / (sum(cols) or 1))
    if not density:
        return 0.0, 0.0
    steady = (statistics.median(density) + min(density)) / 2       # one empty frame counts against the shot
    return round(min(1.0, steady), 3), round(statistics.median(conc), 3)


def crop_path(data, a, b, fraction):
    """Keys [{t, x}] (t from the shot start, x = crop offset 0..1) that follow the subject.

    ``fraction`` is the share of the source width the crop keeps. Returns (keys, info); keys is None
    when the subject jumps around more than a smooth crop can follow.
    """
    width = max(1, min(GW, round(GW * fraction)))
    index = _samples(data, a, b)
    if not index:
        return [{'t': 0.0, 'x': 0.5}], {'static': True, 'missed': 0.0}
    total = [sum(c) for c in zip(*(data['columns'][i] for i in index))]
    anchor, _ = _window(total, width)
    raw = []
    for i in index:
        cols = data['columns'][i]
        raw.append(_centre(cols, _window(cols, width, anchor)[0], width))
    med = [statistics.median(raw[max(0, i - 1):i + 2]) for i in range(len(raw))]
    ema = med[:]
    for i in range(1, len(ema)):
        ema[i] = 0.5 * ema[i - 1] + 0.5 * med[i]
    for i in range(len(ema) - 2, -1, -1):
        ema[i] = 0.5 * ema[i + 1] + 0.5 * ema[i]
    step = data['step']
    path = ema[:]
    for i in range(1, len(path)):
        path[i] = max(path[i - 1] - MAX_PAN * step, min(path[i - 1] + MAX_PAN * step, path[i]))
    missed = sum(abs(r - p) > fraction * 0.45 for r, p in zip(raw, path)) / len(raw)
    info = {'missed': round(missed, 3), 'static': max(path) - min(path) < STATIC}
    if missed > FIT_MISS:
        return None, info

    def offset(c):
        return round(min(1.0, max(0.0, (c - fraction / 2) / (1 - fraction))), 4)

    if info['static']:
        return [{'t': 0.0, 'x': offset(statistics.median(path))}], info
    keys = []
    for i, c in zip(index, path):
        t = round(max(0.0, i * step - a), 3)
        if not keys or t > keys[-1]['t']:
            keys.append({'t': t, 'x': offset(c)})
    return keys[:32], info
