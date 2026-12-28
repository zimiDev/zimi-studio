"""Measured footage health: blur, exposure, repeated footage and multicamera sync offsets.

Read-only. Everything is computed from the pixels and samples of files in ``input/`` with FFmpeg
and pure Python; nothing here guesses content, faces or emotions.
"""
from __future__ import annotations

import array
import math
import re

from . import analysis

VERSION = 1
RATE = 2.0               # picture samples per second
BLUR_LIMIT = 11.0        # blurdetect score at 480 px width: sharp material measures about 5-9
DARK_LUMA, BRIGHT_LUMA = 40, 215
HASH_BITS = 6            # largest Hamming distance (of 64) still counted as the same picture
HASH_MIN_SPREAD = 12     # flat frames (black, fades) are not evidence of repetition
MIN_MATCH = 3            # consecutive one-second samples
SYNC_RATE = 100          # envelope samples per second
SYNC_MIN_SCORE = 0.4     # with 15 s or more of shared sound; short overlaps can match by chance and need more


class SyncError(ValueError):
    """The two recordings cannot be aligned. The message is safe to show."""


def _spans(flags, step, duration, shortest=1.0):
    """[start, end] ranges where consecutive samples are flagged."""
    out, start = [], None
    for i, flag in enumerate([*flags, False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            a, b = start * step, min(duration, i * step)
            if b - a >= min(shortest, duration) - 1e-6:
                out.append([round(a, 2), round(b, 2)])
            start = None
    return out


def _picture(path, duration):
    log = analysis._ffmpeg(['-loglevel', 'error', '-i', path, '-an', '-sn', '-vf',
                            f'fps={RATE},scale=480:-2,format=yuv420p,blurdetect,signalstats,metadata=print:file=-',
                            '-f', 'null', '-'], binary=True).decode('utf-8', 'replace')
    blur = [float(x) for x in re.findall(r'lavfi\.blur=([\d.]+|nan)', log)]
    luma = [float(x) for x in re.findall(r'signalstats\.YAVG=([\d.]+)', log)]
    step = 1 / RATE
    known = sorted(b for b in blur if math.isfinite(b))
    return {'blur_score': round(known[len(known) // 2], 2) if known else None,
            'blurry': _spans([b > BLUR_LIMIT for b in blur], step, duration),
            'mean_luma': round(sum(luma) / len(luma), 1) if luma else None,
            'underexposed': _spans([y < DARK_LUMA for y in luma], step, duration),
            'overexposed': _spans([y > BRIGHT_LUMA for y in luma], step, duration)}


def _hashes(path):
    """One 64-bit difference hash per second; None for frames without enough detail."""
    raw = analysis._ffmpeg(['-loglevel', 'error', '-i', path, '-an', '-sn', '-vf',
                            'fps=1,scale=9:8:flags=area,format=gray', '-f', 'rawvideo', '-'], binary=True)
    out = []
    for i in range(0, len(raw) - 71, 72):
        f = raw[i:i + 72]
        if max(f) - min(f) < HASH_MIN_SPREAD:
            out.append(None)
            continue
        bits = 0
        for y in range(8):
            for x in range(8):
                bits = bits << 1 | (f[y * 9 + x] > f[y * 9 + x + 1])
        out.append(bits)
    return out


def measure(name) -> dict:
    """Blur, exposure and picture hashes of one video (cached by name, size and mtime)."""
    path = analysis._source(name)
    cache = analysis.e.CACHE / (analysis.media_key(name) + '.quality.json')
    data = analysis._read_cache(cache)
    if data and data.get('version') == VERSION:
        return data
    duration = analysis._probe(path)['duration']
    data = {'version': VERSION, 'file': path.name, 'duration': duration, **_picture(path, duration), 'hashes': _hashes(path)}
    analysis._write_cache(cache, data)
    return data


def repeated(a, b):
    """Longest stretch shared by two hash lists: (start in a, start in b, seconds) or None."""
    best = None
    for shift in range(-(len(a) - 1), len(b)):
        run = moving = 0
        previous = None
        for i in range(max(0, -shift), min(len(a), len(b) - shift)):
            x, y = a[i], b[i + shift]
            if x is not None and y is not None and (x ^ y).bit_count() <= HASH_BITS:
                run += 1
                moving += previous is not None and (previous ^ x).bit_count() > HASH_BITS
                previous = x
                # A static shot matches itself at every shift; prefer the alignment with most evidence.
                if run >= MIN_MATCH and (best is None or (run, moving) > best[3]):
                    best = (i - run + 1, i + shift - run + 1, run, (run, moving))
            else:
                run = moving = 0
                previous = None
    return best[:3] if best else None


def report(names) -> dict:
    """Health of each file plus footage that appears in more than one file."""
    files = [measure(n) for n in names]
    same = []
    for i, a in enumerate(files):
        for b in files[i + 1:]:
            hit = repeated(a['hashes'], b['hashes'])
            if hit:
                x, y, n = hit
                same.append({'files': [a['file'], b['file']], 'start': [x, y], 'seconds': n,
                             'share_of_shorter': round(min(1.0, n / max(1, min(len(a['hashes']), len(b['hashes'])))), 2)})
    return {'files': [{k: v for k, v in f.items() if k not in ('hashes', 'version')} for f in files], 'repeated': same,
            'method': 'measured pixels: blurdetect, mean luma and one difference hash per second (1 s resolution)'}


# --------------------------------------------------------------------------- multicamera sync

def _onsets(path):
    """Rises of the log energy envelope, so level and microphone colour matter less than timing."""
    raw = analysis._ffmpeg(['-loglevel', 'error', '-i', path, '-vn', '-sn', '-t', '600', '-ac', '1', '-ar', '8000', '-f', 's16le', '-'],
                           binary=True)
    pcm = array.array('h')
    pcm.frombytes(raw[:len(raw) // 2 * 2])
    hop = 8000 // SYNC_RATE
    env = [math.log1p(sum(abs(v) for v in pcm[i:i + hop]) / hop) for i in range(0, len(pcm) - hop + 1, hop)]
    return [max(0.0, y - x) for x, y in zip(env, env[1:])]


def _correlate(a, b, shift):
    """Normalized correlation of a[i] with b[i + shift] over their overlap."""
    lo, hi = max(0, -shift), min(len(a), len(b) - shift)
    x, y = a[lo:hi], b[lo + shift:hi + shift]
    n = hi - lo
    if n <= 0:
        return 0.0
    mx, my = sum(x) / n, sum(y) / n
    sx = sum(v * v for v in x) - n * mx * mx
    sy = sum(v * v for v in y) - n * my * my
    if sx <= 1e-9 or sy <= 1e-9:
        return 0.0
    return (sum(map(float.__mul__, x, y)) - n * mx * my) / math.sqrt(sx * sy)


def _margin(a, b, shift, rate):
    """(how far the score clears what its overlap demands, score)"""
    seconds = (min(len(a), len(b) - shift) - max(0, -shift)) / rate
    score = _correlate(a, b, shift)
    return score - SYNC_MIN_SCORE - 0.35 * max(0.0, 1 - seconds / 15), score


def sync(a, b, window=60.0) -> dict:
    """Offset between two recordings of the same event, from their sound.

    ``offset`` = source time in ``b`` minus source time in ``a`` of the same instant.
    """
    paths = [analysis._source(n) for n in (a, b)]
    for p in paths:
        if not analysis._probe(p)['audio']:
            raise SyncError(f'{p.name} has no sound to synchronize')
    fine = [_onsets(p) for p in paths]
    k = SYNC_RATE // 20
    coarse = [[sum(x[i:i + k]) for i in range(0, len(x) - k + 1, k)] for x in fine]
    if min(map(len, coarse)) < 40:
        raise SyncError('Both recordings need at least 2 seconds of sound')
    need = max(40, min(200, min(map(len, coarse)) // 3))     # overlap a match must rest on
    reach = int(window * 20)
    lags = range(max(-reach, need - len(coarse[0])), min(reach, len(coarse[1]) - need) + 1)
    scored = sorted(((_margin(*coarse, s, 20), s) for s in lags), reverse=True)[:5]
    best = max(((_margin(*fine, s, SYNC_RATE), s) for _, c in scored for s in range(c * k - 2 * k, c * k + 2 * k + 1)),
               default=((-1.0, 0.0), 0))
    (margin, score), shift = best
    if margin < 0:
        raise SyncError(f'No reliable match in the sound (score {score:.2f}); align these clips by hand')
    return {'a': paths[0].name, 'b': paths[1].name, 'offset': round(shift / SYNC_RATE, 2), 'score': round(score, 2),
            'meaning': 'source time in b = source time in a + offset', 'resolution': 1 / SYNC_RATE}
