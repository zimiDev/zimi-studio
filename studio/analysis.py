"""Measured, local media analysis (FFmpeg + pure Python) and optional local transcription.

Nothing here emits events or edits a timeline. Results are cached in ``engine.CACHE`` keyed by
file name, size and mtime.

``focus`` is a *saliency* estimate (edge magnitude plus frame-difference energy on small gray
frames). It is not face, person or object detection.
"""
from __future__ import annotations

import array
import hashlib
import importlib.util
import json
import math
import os
import re
import subprocess
import tempfile
from operator import add, mul, sub
from pathlib import Path

from . import engine as e

VERSION = 2
SAMPLE_FPS = 2.0           # one sampled frame per 0.5 s
GW, GH = 96, 54            # gray analysis frame
AUDIO_RATE = 8000
SCENE_THRESHOLD = 0.3
SILENCE_MIN = 0.35
DEFAULT_NOISE_DB = -32.0


class TranscriptionUnavailable(RuntimeError):
    """faster-whisper (or its model) is not available locally."""


# --------------------------------------------------------------------------- cache

def _source(name) -> Path:
    return e.source(name)


def media_key(name) -> str:
    p = _source(name)
    st = p.stat()
    return hashlib.sha1(f'{p.name}\0{st.st_size}\0{st.st_mtime_ns}'.encode()).hexdigest()


def _read_cache(p: Path):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _write_cache(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, p)


# --------------------------------------------------------------------------- ffmpeg helpers

def _ffmpeg(args, binary=False):
    r = subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', *map(str, args)], capture_output=True)
    if r.returncode:
        tail = r.stderr.decode('utf-8', 'replace').strip().splitlines()[-1:]
        raise RuntimeError('FFmpeg analysis failed: ' + ' '.join(tail)[:200])
    return r.stdout if binary else r.stderr.decode('utf-8', 'replace')


def _probe(p: Path):
    data = json.loads(e.run(['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', p]).stdout)
    v = next((s for s in data['streams'] if s['codec_type'] == 'video'), None)
    if v is None:
        raise ValueError('No video stream: ' + p.name)
    duration = float(data['format']['duration'])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError('Invalid video duration')
    fps = 0.0
    for key in ('avg_frame_rate', 'r_frame_rate'):
        n, _, d = str(v.get(key, '0/0')).partition('/')
        if float(d or 0):
            fps = float(n) / float(d)
            if fps:
                break
    rotation = 0
    for side in v.get('side_data_list') or []:
        if 'rotation' in side:
            rotation = int(float(side['rotation'])) % 360
    if not rotation and (v.get('tags') or {}).get('rotate'):
        rotation = int(v['tags']['rotate']) % 360
    w, h = int(v['width']), int(v['height'])
    if rotation in (90, 270):     # report display orientation (FFmpeg autorotates on decode)
        w, h = h, w
    return {'duration': round(duration, 3), 'fps': round(fps, 3), 'width': w, 'height': h,
            'rotation': rotation, 'audio': any(s['codec_type'] == 'audio' for s in data['streams'])}


def _loudness(p):
    log = _ffmpeg(['-i', p, '-vn', '-sn', '-af', 'ebur128=peak=true', '-f', 'null', '-'])
    summary = log[log.rfind('Summary:'):]

    def pick(pattern):
        m = re.search(pattern, summary)
        if not m:
            return None
        v = float(m.group(1))
        return v if math.isfinite(v) else None
    return {'I': pick(r'\bI:\s+(-?[\d.]+) LUFS'), 'LRA': pick(r'\bLRA:\s+(-?[\d.]+) LU'),
            'TP': pick(r'Peak:\s+(-?[\d.]+) dBFS')}


def silence_threshold(integrated):
    """Adaptive silencedetect threshold: 16 dB under integrated loudness, clamped."""
    if integrated is None or integrated <= -69:
        return DEFAULT_NOISE_DB
    return round(max(-45.0, min(-24.0, integrated - 16.0)), 1)


def _silences(p, noise_db, duration):
    log = _ffmpeg(['-i', p, '-vn', '-sn', '-af', f'silencedetect=noise={noise_db}dB:d={SILENCE_MIN}', '-f', 'null', '-'])
    out, start = [], None
    for kind, value in re.findall(r'silence_(start|end): (-?[\d.]+)', log):
        t = float(value)
        if kind == 'start':
            start = max(0.0, t)
        elif start is not None:
            out.append([round(start, 3), round(min(t, duration), 3)])
            start = None
    if start is not None and duration - start > 0.05:
        out.append([round(start, 3), round(duration, 3)])
    return out


def _energy(p):
    """RMS level in dBFS for each 0.5 s window of the mono mix."""
    raw = _ffmpeg(['-v', 'error', '-i', p, '-vn', '-sn', '-ac', '1', '-ar', AUDIO_RATE, '-f', 's16le', '-'], binary=True)
    samples = array.array('h')
    samples.frombytes(raw[:len(raw) // 2 * 2])
    step = AUDIO_RATE // 2
    out = []
    for i in range(0, len(samples), step):
        chunk = samples[i:i + step]
        rms = math.sqrt(sum(map(mul, chunk, chunk)) / len(chunk)) / 32768
        out.append(round(max(-90.0, 20 * math.log10(rms)) if rms > 0 else -90.0, 1))
    return out


def _parse_video_log(log, duration):
    """Scene changes, black spans and frozen spans from the FFmpeg log."""
    scenes = sorted({round(float(t), 3) for t in re.findall(r'Parsed_showinfo.*?pts_time:([\d.]+)', log)})
    black = [[round(float(a), 3), round(float(b), 3)]
             for a, b in re.findall(r'black_start:([\d.]+) black_end:([\d.]+)', log)]
    frozen, start = [], None
    for kind, value in re.findall(r'freeze_(start|end): ([\d.]+)', log):
        if kind == 'start':
            start = float(value)
        elif start is not None:
            frozen.append([round(start, 3), round(float(value), 3)])
            start = None
    if start is not None:
        frozen.append([round(start, 3), round(duration, 3)])
    return [s for s in scenes if 0.05 < s < duration - 0.05], black, frozen


def _decode(p, log, color):
    """One video decode: yields gray analysis frames, writes detector messages to ``log`` and small RGB
    frames for the subject tracker to the file ``color``, so the source is not decoded a second time."""
    size = GW * GH
    graph = ('[0:v:0]split=2[e][f];'
             '[e]scale=320:-2,blackdetect=d=0.3:pix_th=0.10,freezedetect=n=-60dB:d=1.5,'
             f"select='gt(scene,{SCENE_THRESHOLD})',showinfo,nullsink;"
             f'[f]fps={SAMPLE_FPS},split=2[g][c];[g]scale={GW}:{GH}:flags=area,format=gray[fr];'
             f'[c]scale={GW}:{GH}:flags=area,format=rgb24[rgb]')
    proc = subprocess.Popen(['ffmpeg', '-hide_banner', '-nostdin', '-nostats', '-v', 'info', '-i', str(p), '-an', '-sn',
                             '-filter_complex', graph, '-map', '[fr]', '-f', 'rawvideo', 'pipe:1',
                             '-map', '[rgb]', '-f', 'rawvideo', '-y', str(color)],
                            stdout=subprocess.PIPE, stderr=log)
    try:
        while True:
            frame = proc.stdout.read(size)
            if len(frame) < size:
                break
            yield frame
        if proc.wait():
            raise RuntimeError('FFmpeg video analysis failed')
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def _video(p, duration):
    """(gray frames, scenes, black, frozen). Also caches the subject track of ``p``."""
    from . import reframe
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as log:
        color = Path(tmp) / 'rgb.raw'
        frames = list(_decode(p, log, color))
        with color.open('rb') as f:
            reframe.store(p.name, f)
        log.seek(0)
        scenes, black, frozen = _parse_video_log(log.read().decode('utf-8', 'replace'), duration)
    return frames, scenes, black, frozen


def _centroid(acc, duration_frames):
    mean = sum(acc) / len(acc)
    # Subtract twice the mean so uniform texture does not drag the centre to the middle.
    weights = [v - 2 * mean if v > 2 * mean else 0 for v in acc]
    total = sum(weights)
    if not total or not duration_frames:
        return 0.5, 0.5
    cols = [sum(weights[x::GW]) for x in range(GW)]
    rows = [sum(weights[y * GW:(y + 1) * GW]) for y in range(GH)]
    x = sum((i + 0.5) * v for i, v in enumerate(cols)) / total / GW
    y = sum((i + 0.5) * v for i, v in enumerate(rows)) / total / GH
    return round(x, 3), round(y, 3)


def _picture(frames, scenes, duration):
    """Motion, sharpness, brightness and saliency centre per sample, and saliency focus per scene."""
    size = GW * GH
    bounds = [0.0, *scenes, duration]
    spans = list(zip(bounds[:-1], bounds[1:]))
    motion, sharp, bright, points = [], [], [], []
    focus, acc, count, span = [], [0] * size, 0, 0
    prev = None

    def close():
        x, y = _centroid(acc, count)
        a, b = spans[span]
        focus.append({'start': round(a, 3), 'end': round(b, 3), 'x': x, 'y': y, 'method': 'saliency'})

    for i, f in enumerate(frames):
        t = i / SAMPLE_FPS
        while span < len(spans) - 1 and t >= spans[span][1] - 1e-6:
            close()
            acc, count, span, prev = [0] * size, 0, span + 1, None
        dx = list(map(abs, map(sub, f[1:], f[:-1])))
        dx.append(0)
        for x in range(GW - 1, size, GW):     # no edge across the row wrap
            dx[x] = 0
        dy = list(map(abs, map(sub, f[GW:], f[:-GW])))
        dy.extend([0] * GW)
        edges = list(map(add, dx, dy))
        sharp.append(round(sum(edges) / size, 3))
        bright.append(round(sum(f) / size / 255, 3))
        if prev is None:
            motion.append(0.0)
            sal = edges
        else:
            diff = list(map(abs, map(sub, f, prev)))
            motion.append(round(sum(diff) / size / 255, 5))
            sal = list(map(add, edges, map(mul, diff, [3] * size)))
        points.append(list(_centroid(sal, 1)))
        acc = list(map(add, acc, sal))
        count += 1
        prev = f
    while span < len(spans):
        close()
        acc, count = [0] * size, 0
        span += 1
    return motion, sharp, bright, focus, points


# --------------------------------------------------------------------------- public

def cached(name):
    """The cached analysis of a video, or None. Never computes."""
    data = _read_cache(e.CACHE / f'{media_key(name)}.analysis.json')
    return data if data and data.get('version') == VERSION else None


def analyze(name, progress=None) -> dict:
    """Measured facts about one input video (cached). ``progress(fraction, label)`` is optional."""
    p = _source(name)
    cache = e.CACHE / f'{media_key(name)}.analysis.json'
    data = _read_cache(cache)
    if data and data.get('version') == VERSION:
        if progress:
            progress(1.0, 'cached')
        return data

    def step(f, label):
        if progress:
            progress(f, label)
    step(0.0, 'probe')
    info = _probe(p)
    duration = info['duration']
    loud, silences, energy, noise = {'I': None, 'LRA': None, 'TP': None}, [], [], None
    if info['audio']:
        step(0.1, 'loudness')
        loud = _loudness(p)
        noise = silence_threshold(loud['I'])
        step(0.25, 'silence')
        silences = _silences(p, noise, duration)
        step(0.4, 'energy')
        energy = _energy(p)
    step(0.5, 'video')
    frames, scenes, black, frozen = _video(p, duration)
    step(0.75, 'motion')
    motion, sharp, bright, focus, points = _picture(frames, scenes, duration)
    data = {'version': VERSION, 'name': p.name, **info, 'silences': silences, 'silence_threshold_db': noise,
            'scenes': scenes, 'loudness': loud, 'energy': energy, 'motion': motion, 'sharpness': sharp,
            'brightness': bright, 'sample_interval': 1 / SAMPLE_FPS, 'black': black, 'frozen': frozen,
            'focus': focus, 'focus_samples': points}
    _write_cache(cache, data)
    step(1.0, 'done')
    return data


def whisper_available() -> bool:
    try:
        return importlib.util.find_spec('faster_whisper') is not None
    except (ImportError, ValueError):
        return False


def model_dir():
    """ZIMI_MODEL_DIR, else the project venv's model folder if present, else the HF default."""
    if os.environ.get('ZIMI_MODEL_DIR'):
        return os.environ['ZIMI_MODEL_DIR']
    local = e.ROOT / '.venv' / 'models'
    return str(local) if local.is_dir() else None


def transcribe(name, language=None, model='small', allow_download=False) -> dict:
    """Local faster-whisper transcription (cached).

    The model is loaded from disk only, unless ``allow_download`` (operator consent) or
    ``ZIMI_ALLOW_MODEL_DOWNLOAD=1`` is set.
    """
    p = _source(name)
    if language in ('', 'auto'):
        language = None
    if language is not None and not re.fullmatch(r'[a-z]{2,3}', language):
        raise ValueError('Invalid language code')
    if not re.fullmatch(r'[a-z0-9.-]{1,40}', model):
        raise ValueError('Invalid model name')
    cache = e.CACHE / f'{media_key(name)}.{model}.{language or "auto"}.transcript.json'
    data = _read_cache(cache)
    if data:
        return data
    if not _probe(p)['audio']:
        data = {'language': language, 'segments': [], 'model': model}
        _write_cache(cache, data)
        return data
    if not whisper_available():
        raise TranscriptionUnavailable('faster-whisper is not installed in this Python environment')
    allow_download = allow_download or os.environ.get('ZIMI_ALLOW_MODEL_DOWNLOAD') == '1'
    try:
        from faster_whisper import WhisperModel
        engine = WhisperModel(model, device='cpu', compute_type='int8', download_root=model_dir(),
                              local_files_only=not allow_download)
    except Exception as ex:
        raise TranscriptionUnavailable(f'Whisper model {model!r} is not available locally: {str(ex)[:160]}') from ex
    # Decode with FFmpeg and pass samples, so transcription does not depend on the installed PyAV version.
    import numpy as np          # ships with faster-whisper
    raw = _ffmpeg(['-v', 'error', '-i', p, '-vn', '-sn', '-ac', '1', '-ar', '16000', '-f', 'f32le', '-'], binary=True)
    audio = np.frombuffer(raw, dtype=np.float32).copy()
    segments, info = engine.transcribe(audio, language=language, word_timestamps=True, vad_filter=True)
    out = []
    for s in segments:
        words = [{'start': round(float(w.start), 3), 'end': round(float(w.end), 3), 'word': w.word.strip(),
                  'prob': round(float(w.probability), 3)} for w in (s.words or []) if w.word.strip()]
        out.append({'start': round(float(s.start), 3), 'end': round(float(s.end), 3), 'text': s.text.strip(), 'words': words})
    data = {'language': info.language, 'segments': out, 'model': model}
    _write_cache(cache, data)
    return data
