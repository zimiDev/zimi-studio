"""Encoder detection (real test encode) and codec arguments.  CPU (libx264) always works.

GPU argument sets are only verified at the argument level on machines without the hardware.
"""
from __future__ import annotations

import subprocess

VAAPI_DEVICE = '/dev/dri/renderD128'
_CODECS = {'nvenc': 'h264_nvenc', 'vaapi': 'h264_vaapi', 'qsv': 'h264_qsv'}
_CACHE: dict | None = None


def global_args(encoder):
    """Arguments that must precede the inputs."""
    return ['-vaapi_device', VAAPI_DEVICE] if encoder == 'vaapi' else []


def filter_suffix(encoder):
    """Filter appended to the end of the video graph (frame upload for VAAPI)."""
    return ',format=nv12,hwupload' if encoder == 'vaapi' else ''


def video_args(encoder, quality='full'):
    """Codec arguments.  ``quality`` is 'full', 'preview' or 'segment' / 'segment-preview'."""
    preview = quality in ('preview', 'segment-preview')
    segment = quality.startswith('segment')
    if encoder == 'nvenc':
        cq = 26 if preview else 17 if segment else 19
        return ['-c:v', 'h264_nvenc', '-preset', 'p2' if preview else 'p5', '-rc', 'vbr', '-cq', str(cq),
                '-b:v', '0', '-pix_fmt', 'yuv420p']
    if encoder == 'vaapi':
        return ['-c:v', 'h264_vaapi', '-rc_mode', 'CQP', '-qp', '26' if preview else '17' if segment else '19']
    if encoder == 'qsv':
        return ['-c:v', 'h264_qsv', '-preset', 'veryfast' if preview else 'medium',
                '-global_quality', '26' if preview else '17' if segment else '19', '-pix_fmt', 'nv12']
    if preview:
        preset, crf = ('veryfast', 20) if segment else ('veryfast', 23)
    else:
        preset, crf = ('fast', 15) if segment else ('medium', 18)
    return ['-c:v', 'libx264', '-preset', preset, '-crf', str(crf), '-pix_fmt', 'yuv420p']


def _works(encoder):
    args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', *global_args(encoder), '-f', 'lavfi', '-i',
            'color=black:s=320x240:r=30:d=0.1', '-vf', 'null' + filter_suffix(encoder), '-frames:v', '1',
            '-c:v', _CODECS[encoder], '-f', 'null', '-']
    try:
        return subprocess.run(args, capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def detect(refresh=False):
    global _CACHE
    if _CACHE is None or refresh:
        _CACHE = {'cpu': True, **{k: _works(k) for k in _CODECS}}
    return dict(_CACHE)


def resolve(encoder='auto'):
    """Pick a usable encoder; anything unavailable falls back to CPU."""
    if encoder == 'cpu':
        return 'cpu'
    found = detect()
    if encoder == 'auto':
        return next((k for k in ('nvenc', 'qsv', 'vaapi') if found[k]), 'cpu')
    return encoder if found.get(encoder) else 'cpu'
