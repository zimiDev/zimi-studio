"""Contact sheets, so an agent can see the footage it cuts and the render it made.

One JPEG grid per request, cached under ``projects/.cache``. Every cell carries its time (source
seconds for input footage, output seconds for a render).
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

from . import analysis
from . import engine as e
from . import timeline

MAX_COUNT = 16          # get_frames, get_render_frames
MAX_SCENES = 30         # get_scene_frames
MAX_WIDTH = 320
MIN_WIDTH = 80
FONT = Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')


def _run(args):
    r = subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', '-loglevel', 'error', '-y', *map(str, args)],
                       capture_output=True, timeout=120)
    if r.returncode:
        raise RuntimeError('FFmpeg could not extract a frame')


def _stamp(t):
    m, s = divmod(t, 60)
    return f'{int(m)}\\:{s:04.1f}'


def _sheet(src, ident, info, times, width, columns):
    """(JPEG path, cell size) of a grid of the frames of ``src`` at ``times`` (seconds).

    ``ident`` changes whenever the file does; ``info`` has its ``width`` and ``height``.
    """
    key = hashlib.sha1(f'{ident}|{width}|{columns}|{times}'.encode()).hexdigest()
    out = e.CACHE / f'{key}.sheet.jpg'
    cell_h = max(2, round(width * info['height'] / info['width'] / 2) * 2)
    if out.is_file():
        return out, (width, cell_h)
    e.CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=e.CACHE, prefix='sheet-') as work:
        for n, t in enumerate(times):
            chain = f'scale={width}:{cell_h},setsar=1'
            if FONT.is_file():
                chain += (f",drawtext=fontfile={FONT}:text='{_stamp(t)}':x=4:y=4:fontsize={max(12, width // 16)}:"
                          'fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=3')
            cell = Path(work) / f'c{n:03}.png'
            _run(['-ss', f'{t:.3f}', '-i', src, '-frames:v', '1', '-vf', chain, cell])
            if not cell.is_file():          # past the last frame
                _run(['-f', 'lavfi', '-i', f'color=black:s={width}x{cell_h}', '-frames:v', '1', cell])
        rows = -(-len(times) // columns)
        tmp = Path(work) / 'sheet.jpg'
        _run(['-framerate', '1', '-i', Path(work) / 'c%03d.png', '-vf', f'tile={columns}x{rows}:padding=4:color=white',
              '-frames:v', '1', '-q:v', '4', tmp])
        os.replace(tmp, out)
    return out, (width, cell_h)


def _clamp_width(width):
    return int(max(MIN_WIDTH, min(MAX_WIDTH, width))) // 2 * 2


def _source_sheet(name, times, width, columns):
    src = timeline.media_path(name, ('video',))
    return _sheet(src, analysis.media_key(src.name), timeline.media_info(src.name, ('video',)), times, width, columns)


def _even_times(duration, start, end, count):
    """Middles of ``count`` equal slices of ``start``..``end``."""
    a = max(0.0, float(start or 0))
    b = min(duration, float(duration if end is None else end))
    if not a < b:
        raise ValueError('start must be before end and inside the file')
    count = int(max(1, min(MAX_COUNT, count)))
    step = (b - a) / count
    return [round(max(0.0, min(duration - 0.05, a + (i + 0.5) * step)), 2) for i in range(count)]


def frames(name, start=None, end=None, count=8, width=240):
    """Evenly spaced frames of one source between ``start`` and ``end``."""
    times = _even_times(timeline.media_info(name, ('video',))['duration'], start, end, count)
    columns = min(4, len(times))
    path, cell = _source_sheet(name, times, _clamp_width(width), columns)
    return {'path': path, 'times': times, 'columns': columns, 'cell': cell}


def render_frames(path, start=None, end=None, count=12, width=240):
    """Evenly spaced frames of a rendered output file. ``path`` is chosen by the caller, never by a model."""
    info = e.probe(path)
    st = path.stat()
    times = _even_times(info['duration'], start, end, count)
    columns = min(4, len(times))
    out, cell = _sheet(path, f'render|{path.name}|{st.st_size}|{st.st_mtime_ns}', info, times, _clamp_width(width), columns)
    return {'path': out, 'times': times, 'columns': columns, 'cell': cell, 'duration': round(info['duration'], 2)}


def scene_frames(name, width=240):
    """One frame from the middle of each detected scene, sampled evenly when there are too many."""
    info = analysis.analyze(name)
    bounds = [0.0, *info['scenes'], info['duration']]
    scenes = [(a, b) for a, b in zip(bounds[:-1], bounds[1:]) if b - a >= 0.2]
    total = len(scenes)
    if total > MAX_SCENES:
        scenes = [scenes[int((i + 0.5) * total / MAX_SCENES)] for i in range(MAX_SCENES)]
    times = [round((a + b) / 2, 2) for a, b in scenes]
    columns = min(5, len(times))
    path, cell = _source_sheet(name, times, _clamp_width(width), columns)
    return {'path': path, 'times': times, 'columns': columns, 'cell': cell, 'total_scenes': total,
            'scenes': [[round(a, 2), round(b, 2)] for a, b in scenes]}
