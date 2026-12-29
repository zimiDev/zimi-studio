"""Loopback-only HTTP server for the VIDROK editor. Endpoints are documented in docs/API.md.

Security model (kept from v0.2): loopback bind, Host / Origin / Sec-Fetch-Site checks on every
request, nosniff, no-store, frame DENY, bounded bodies, strict file-name regexes, range requests,
and error messages that never expose paths outside the project.

Feature modules (presets, render, jobs, ...) are imported lazily: a missing one turns into
``503 {"error": "<feature> not available yet"}`` so the UI can degrade honestly.
"""
from __future__ import annotations

import array
import hashlib
import importlib
import json
import math
import mimetypes
import os
import re
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__
from . import engine as e
from . import timeline as T
from .catalog import list_styles

QUEUE_LIMIT = 20

MAX_VIDEO = 1024 * 1024 * 1024
MAX_OTHER = 50 * 1024 * 1024
MAX_JSON = 2 * 1024 * 1024
JOB_RE = r'[a-f0-9]{12}'
ID_RE = r'[a-z0-9][a-z0-9_-]{0,63}'
OUTPUT_RE = re.compile(r'[a-f0-9]{12}(\.preview)?\.(mp4|jpg|json|csv|xml|srt|ass|txt|qa\.json)')
SEGMENT_RE = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}\.(mp4|jpg)')
TERMINAL = {'complete', 'failed', 'cancelled', 'job.complete', 'job.failed', 'job.cancelled', 'job.interrupted'}
CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self'; "
       "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
TYPES = {'.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.html': 'text/html; charset=utf-8', '.svg': 'image/svg+xml', '.json': 'application/json',
         '.srt': 'text/plain; charset=utf-8', '.ass': 'text/plain; charset=utf-8', '.txt': 'text/plain; charset=utf-8',
         '.csv': 'text/csv; charset=utf-8', '.xml': 'application/xml', '.mp4': 'video/mp4', '.jpg': 'image/jpeg',
         '.mov': 'video/quicktime', '.mkv': 'video/x-matroska', '.webm': 'video/webm', '.m4v': 'video/mp4',
         '.opus': 'audio/ogg', '.flac': 'audio/flac', '.m4a': 'audio/mp4'}

LOCK = threading.Lock()
STOPPING = threading.Event()
PROC: subprocess.Popen | None = None
ACTIVE: str | None = None
ACTIVE_MODE: str | None = None
CANCELLED: set[str] = set()
QUEUE: list[tuple[str, str, bool]] = []     # waiting (job, mode, resume); guarded by LOCK
PUMP: threading.Timer | None = None
FFMPEG_SLOTS = threading.Semaphore(2)
ANALYSIS: dict[str, dict] = {}
ANALYSIS_LOCK = threading.Lock()


class ApiError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------- helpers

def safe_error(message) -> str:
    """Client-safe error text: project paths become relative, other absolute paths lose directories."""
    s = str(message).replace(str(e.ROOT) + os.sep, '').replace(str(e.ROOT), '.')
    s = re.sub(r'(?<![\w.])(?:/[^\s\'":,/]+)+/([^\s\'":,/]+)', r'\1', s)
    return (s.strip() or 'Request failed')[:250]


def lazy(module, attr, feature):
    """Return ``studio.<module>.<attr>`` or raise a 503 the UI understands."""
    try:
        mod = importlib.import_module(f'{__package__}.{module}')
        return getattr(mod, attr)
    except (ImportError, AttributeError) as ex:
        raise ApiError(f'{feature} not available yet', 503) from ex


def optional(module, attr, *args, default=None):
    """Best-effort capability probe: never fails the request."""
    try:
        return lazy(module, attr, module)(*args)
    except Exception:
        return default


def media_kind(path: Path):
    ext = path.suffix.lower()
    if ext in e.VIDEO_EXT:
        return 'video'
    if ext in T.AUDIO_EXT:
        return 'audio'
    if ext in T.IMAGE_EXT:
        return 'image'
    return None


def media_file(name):
    try:
        return T.media_path(name, ('video', 'audio', 'image'))
    except ValueError as ex:
        raise ApiError(str(ex), 404) from None


def media_key(p: Path) -> str:
    st = p.stat()
    return hashlib.sha1(f'{p.name}|{st.st_size}|{st.st_mtime_ns}'.encode()).hexdigest()


def job_path(job) -> Path:
    """Existing project directory only (engine.job_dir would create it)."""
    if not re.fullmatch(JOB_RE, job or ''):
        raise ApiError('Invalid job id', 400)
    p = e.PROJECTS / job
    if p.is_symlink() or not p.is_dir():
        raise ApiError('Unknown project', 404)
    return p


def read_rows(p: Path) -> list:
    if not p.is_file():
        return []
    rows = []
    with p.open(encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows


def public_event(row):
    if isinstance(row, dict) and isinstance(row.get('message'), str) and '/' in row['message']:
        row = {**row, 'message': safe_error(row['message'])}
    return row


def read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


# --------------------------------------------------------------------------- capabilities and media

def capabilities():
    claude = optional('claude_bridge', 'status', default='missing')
    whisper = worker_has_whisper()
    encoders = optional('encoders', 'detect')
    presets = optional('presets', 'describe')
    try:
        lazy('render', 'render_timeline', 'Rendering')
        lazy('jobs', 'create', 'Jobs')
        render = True
    except Exception:
        render = False
    return {'claude': claude == 'ready', 'claude_status': claude, 'whisper': bool(whisper), 'whisper_checked': whisper is not None,
            'render': render, 'encoders': encoders, 'presets': presets,
            'formats': {k: list(v) for k, v in T.FORMATS.items()}, 'ops': sorted(T.OPS),
            'motion': optional('motion', 'capabilities'),
            'modules': {m: (e.ROOT / 'studio' / f'{m}.py').is_file()
                        for m in ('presets', 'render', 'jobs', 'analysis', 'trends', 'brand', 'encoders', 'claude_bridge')}}


def media_list():
    out = []
    if not e.INPUT.is_dir():
        return out
    for p in sorted(e.INPUT.iterdir(), key=lambda x: x.name.lower()):
        kind = media_kind(p)
        if not kind or p.is_symlink() or not p.is_file():
            continue
        try:
            e.safe_name(p.name)
            meta = dict(T.media_info(p.name, ('video', 'audio', 'image')))
        except Exception:
            continue
        if kind == 'image':
            meta['duration'] = None
        meta.update(name=p.name, kind=kind, size=p.stat().st_size, analyzed=analysis_cached(p))
        out.append(meta)
    return out


def analysis_cached(p: Path) -> bool:
    if ANALYSIS.get(media_key(p), {}).get('status') == 'done':
        return True
    key = optional('analysis', 'media_key', p.name) if media_kind(p) == 'video' else None
    return bool(key) and (e.CACHE / f'{key}.analysis.json').is_file()


def analysis(name, wait=20.0):
    """Cached-or-compute analysis in one background thread per media file."""
    p = media_file(name)
    if media_kind(p) != 'video':
        raise ApiError('Analysis is available for video files', 404)
    analyze = lazy('analysis', 'analyze', 'Analysis')
    key = media_key(p)
    with ANALYSIS_LOCK:
        entry = ANALYSIS.get(key)
        if not entry or entry['status'] == 'failed':
            entry = ANALYSIS[key] = {'status': 'running', 'done': threading.Event()}

            def work(entry=entry, name=p.name):
                try:
                    with FFMPEG_SLOTS:
                        entry['result'] = analyze(name)
                    entry['status'] = 'done'
                except Exception as ex:
                    entry['status'], entry['error'] = 'failed', safe_error(ex)
                finally:
                    entry['done'].set()

            threading.Thread(target=work, daemon=True).start()
    entry['done'].wait(wait)
    if entry['status'] == 'done':
        return 200, entry['result']
    if entry['status'] == 'failed':
        raise ApiError(entry.get('error', 'Analysis failed'), 422)
    return 202, {'status': 'running'}


def waveform(name, rate=4):
    """Peak amplitude of the source audio, ``rate`` values per second, cached."""
    p = media_file(name)
    if media_kind(p) == 'image':
        raise ApiError('Images have no audio', 404)
    cache = e.CACHE / f'wave-{media_key(p)}.json'
    data = read_json(cache)
    if data:
        return data
    step = 8000 // rate
    peaks = []
    with FFMPEG_SLOTS:
        proc = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', str(p), '-vn', '-ac', '1', '-ar', '8000', '-f', 's16le', '-'],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        timer = threading.Timer(180, proc.kill)
        timer.start()
        try:
            while len(peaks) < 3600 * rate:
                chunk = proc.stdout.read(step * 2)
                if not chunk:
                    break
                s = array.array('h')
                s.frombytes(chunk[:len(chunk) // 2 * 2])
                if s:
                    peaks.append(round(min(1.0, max(max(s), -min(s)) / 32768), 3))
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            timer.cancel()
    data = {'name': p.name, 'rate': rate, 'peaks': peaks, 'audio': bool(peaks)}
    e.CACHE.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(data), encoding='utf-8')
    return data


def thumbs(name, n):
    """One horizontal JPEG sprite with ``n`` frames sampled evenly over the source."""
    p = media_file(name)
    kind = media_kind(p)
    if kind == 'audio':
        raise ApiError('Audio has no picture', 404)
    n = 1 if kind == 'image' else max(1, min(24, n))
    out = e.CACHE / f'thumbs-{media_key(p)}-{n}.jpg'
    if out.is_file():
        return out
    e.CACHE.mkdir(parents=True, exist_ok=True)
    duration = 0 if kind == 'image' else T.media_info(p.name)['duration']
    args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y']
    for i in range(n):
        if kind == 'video':
            args += ['-ss', f'{duration * (i + 0.5) / n:.3f}']
        args += ['-i', str(p)]
    chains = [f'[{i}:v]scale=-2:120,setsar=1,trim=end_frame=1[t{i}]' for i in range(n)]
    graph = ';'.join(chains)
    if n > 1:
        graph += ';' + ''.join(f'[t{i}]' for i in range(n)) + f'hstack=inputs={n}[out]'
    else:
        graph += ';[t0]null[out]'
    tmp = out.with_name(f'{out.stem}.{threading.get_ident()}.tmp.jpg')
    with FFMPEG_SLOTS:
        try:
            subprocess.run(args + ['-filter_complex', graph, '-map', '[out]', '-frames:v', '1', '-q:v', '5', str(tmp)],
                           check=True, capture_output=True, timeout=120)
            os.replace(tmp, out)
        except (subprocess.SubprocessError, OSError):
            raise ApiError('Could not create thumbnails', 422) from None
        finally:
            tmp.unlink(missing_ok=True)
    return out


# --------------------------------------------------------------------------- jobs and worker

def python_executable() -> str:
    venv = e.ROOT / '.venv' / 'bin' / 'python'
    return str(venv) if venv.is_file() else sys.executable


_WHISPER_CACHE = {}


def worker_has_whisper() -> bool:
    """Whether the interpreter that runs jobs (the project venv if present) can import faster-whisper."""
    exe = python_executable()
    if exe not in _WHISPER_CACHE:
        try:
            r = subprocess.run([exe, '-c', 'import importlib.util,sys;sys.exit(importlib.util.find_spec("faster_whisper") is None)'],
                               capture_output=True, timeout=20)
            _WHISPER_CACHE[exe] = r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _WHISPER_CACHE[exe] = False
    return _WHISPER_CACHE[exe]


def worker_command(job, resume=False) -> list:
    return [python_executable(), '-m', 'studio.worker', job] + (['--resume'] if resume else [])


def worker_running(job=None) -> bool:
    return bool(PROC and PROC.poll() is None and (job is None or job == ACTIVE))


def outside_worker():
    """Job rendered by a worker this server did not start (command line or a Claude session), or None."""
    alive = optional_attr('jobs', 'worker_alive')
    rows = optional('jobs', 'list_jobs', default=[])
    return next((s['job'] for s in rows if alive and s.get('status') in ('queued', 'running') and s['job'] != ACTIVE
                 and alive(s.get('pid'), s['job'])), None)


def submit(job, mode, resume=False) -> int:
    """Start the job now, or put it in the queue. Caller holds LOCK. Returns its queue position (0 = started)."""
    if any(q[0] == job for q in QUEUE) or worker_running(job):
        raise ApiError('This project is already rendering or waiting in the queue', 409)
    if len(QUEUE) >= QUEUE_LIMIT:
        raise ApiError(f'The render queue is full ({QUEUE_LIMIT} jobs)', 409)
    QUEUE.append((job, mode, resume))
    pump()
    position = queue_position(job)
    if position:
        set_job = optional_attr('jobs', 'set_status')
        if set_job:
            set_job(job, 'queued', pid=None, waiting=True)
        system_event(job, 'job.queued', f'Waiting in the render queue, position {position}')
    return position


def queue_position(job) -> int:
    return next((i + 1 for i, q in enumerate(QUEUE) if q[0] == job), 0)


def pump():
    """Start the next waiting job when the single worker slot is free. Caller holds LOCK."""
    global PUMP
    while QUEUE and not worker_running():
        if outside_worker():            # not our child: look again shortly
            if PUMP is None or not PUMP.is_alive():
                PUMP = threading.Timer(2, pump_later)
                PUMP.daemon = True
                PUMP.start()
            return
        job, mode, resume = QUEUE.pop(0)
        try:
            spawn_worker(job, mode, resume)
        except Exception as ex:         # a deleted project must not block the ones behind it
            print(f'Could not start queued job {job}: {safe_error(ex)}', file=sys.stderr)


def pump_later():
    global PUMP
    with LOCK:
        PUMP = None
        pump()


def spawn_worker(job, mode, resume=False):
    """Start the single heavy worker. Caller holds LOCK and has checked worker_running()."""
    global PROC, ACTIVE, ACTIVE_MODE
    # Queued before the process exists, so a kill during start-up still leaves a recoverable state.
    queue_status = optional_attr('jobs', 'set_status')
    if queue_status:
        queue_status(job, 'queued', pid=None, waiting=False)
    with (e.job_dir(job) / 'worker.log').open('a') as log:
        PROC = subprocess.Popen(worker_command(job, resume), cwd=e.ROOT, stdout=log, stderr=log, start_new_session=True)
    ACTIVE, ACTIVE_MODE = job, mode
    CANCELLED.discard(job)
    start = len(read_rows(e.job_dir(job) / 'events.jsonl'))
    threading.Thread(target=watch, args=(PROC, job, start), daemon=True).start()


def watch(proc, job, start):
    global PROC, ACTIVE, ACTIVE_MODE
    code = proc.wait()
    with LOCK:
        try:
            actions = {r.get('action') for r in read_rows(e.PROJECTS / job / 'events.jsonl')[start:]}
            if job in CANCELLED:
                CANCELLED.discard(job)
                if not actions & {'job.cancelled', 'cancelled'}:
                    system_event(job, 'job.cancelled', 'Production stopped by operator')
                set_status(job, 'cancelled')
            elif code and not actions & {'job.failed', 'failed', 'job.cancelled'}:
                system_event(job, 'job.failed', f'Worker exited with code {code}; see the project log')
                set_status(job, 'failed')
        except OSError:
            pass
        if PROC is proc:
            PROC, ACTIVE, ACTIVE_MODE = None, None, None
            if not STOPPING.is_set():
                pump()


def set_status(job, status):
    """Record a terminal status when the worker could not do it itself."""
    state = optional('jobs', 'state', job)
    if isinstance(state, dict) and state.get('status') in ('running', 'queued'):
        fn = optional_attr('jobs', 'set_status')
        if fn:
            fn(job, status, pid=None)


def system_event(job, action, message):
    e.append_event(job, {'time': time.time(), 'origin': 'system', 'agent': 'system', 'agent_id': 'system',
                         'action': action, 'message': message})


def job_outputs(job):
    if not e.OUTPUT.is_dir():
        return []
    return sorted(p.name for p in e.OUTPUT.glob(job + '.*') if OUTPUT_RE.fullmatch(p.name) and not p.is_symlink())


def job_summary(job):
    j = e.PROJECTS / job
    state = optional('jobs', 'state', job) or read_json(j / 'state.json', {}) or {}
    tl = read_json(j / 'timeline.json')
    request = read_json(j / 'request.json', {}) or {}
    files = [c.get('file') for c in (tl or {}).get('tracks', {}).get('video', [])] or request.get('files') or []
    outputs = job_outputs(job)
    return {'job': job, 'state': state, 'version': (tl or {}).get('version'), 'has_timeline': tl is not None,
            'title': (files[0] if files else 'Empty project'), 'format': (tl or request).get('format'),
            'mode': request.get('mode'), 'running': worker_running(job), 'queued': queue_position(job), 'outputs': outputs,
            'updated': j.stat().st_mtime}


def job_detail(job):
    j = job_path(job)
    data = job_summary(job)
    data['resumable'] = bool(optional('jobs', 'resumable', job, default=False)) and not worker_running(job) and not data['queued']
    data['segments'] = sorted(p.name for p in (j / 'segments').glob('*.mp4') if SEGMENT_RE.fullmatch(p.name)) if (j / 'segments').is_dir() else []
    data['decisions'] = read_json(j / 'decisions.json')
    data['busy'] = ACTIVE if worker_running() else None
    return data


def job_list():
    if not e.PROJECTS.is_dir():
        return {'active': None, 'queue': [], 'jobs': []}
    names = [p.name for p in e.PROJECTS.iterdir() if p.is_dir() and not p.is_symlink() and re.fullmatch(JOB_RE, p.name)]
    names.sort(key=lambda n: (e.PROJECTS / n).stat().st_mtime, reverse=True)
    return {'active': ACTIVE if worker_running() else None, 'queue': [q[0] for q in list(QUEUE)], 'jobs': [job_summary(n) for n in names[:60]]}


def _files(body, kinds=('video', 'audio', 'image'), required=False):
    files = body.get('files') or []
    if not isinstance(files, list) or len(files) > 40 or len(set(map(str, files))) != len(files) or (required and not files):
        raise ApiError('Choose between 1 and 40 different media files' if required else 'Invalid file list')
    for f in files:
        try:
            T.media_path(f, kinds)
        except ValueError as ex:
            raise ApiError(str(ex)) from None
    return files


def _style(value, auto=True):
    if value == 'auto' and auto:
        return value
    if value not in e.STYLES:
        raise ApiError('Unknown style')
    return value


def validate_request(body):
    """Validate an assemble request (modes: auto | claude)."""
    mode = body.get('mode', 'auto')
    quality = body.get('quality', 'preview')
    if mode not in ('auto', 'claude') or quality not in ('preview', 'full'):
        raise ApiError('Invalid mode or quality')
    if mode == 'claude':
        if body.get('consent') is not True:
            raise ApiError('Explicit consent required to send project metadata, brief, sampled video frames and optional transcript to Claude')
        if not optional('claude_bridge', 'available', default=False):
            raise ApiError('Claude Code is not signed in. Run "claude" in a terminal and sign in, or use Auto (local) mode.'
                           if optional('claude_bridge', 'status') == 'signed-out' else
                           'Claude Code CLI not found. Install and sign in on this computer, or use Auto (local) mode.')
    files = _files(body, required=True)
    if not any(Path(f).suffix.lower() in e.VIDEO_EXT for f in files):
        raise ApiError('Add at least one video. Music and images are used together with footage.')
    style = _style(body.get('style', 'auto'))
    fmt = body.get('format', '9:16')
    language = body.get('language', 'auto')
    pace = body.get('pace')
    trend_ids = body.get('trend_ids') or []
    try:
        duration = float(body.get('duration', 30))
    except (TypeError, ValueError):
        raise ApiError('Duration must be a number') from None
    if fmt not in T.FORMATS or language not in ('uz', 'en', 'ru', 'auto') or not math.isfinite(duration) or not 3 <= duration <= 600:
        raise ApiError('Invalid format, language or duration (3–600 s)')
    if pace not in (None, '', 'calm', 'balanced', 'fast'):
        raise ApiError('Invalid pace')
    if not isinstance(trend_ids, list) or len(trend_ids) > 10 or any(not re.fullmatch(ID_RE, str(t)) for t in trend_ids):
        raise ApiError('Invalid trend selection')
    brief = str(body.get('brief', ''))
    if len(brief) > 2000:
        raise ApiError('Brief is limited to 2000 characters')
    return {'mode': mode, 'quality': quality, 'files': files, 'brief': brief, 'style': style, 'format': fmt,
            'duration': duration, 'language': language, 'transcribe': body.get('transcribe') is True,
            'consent': body.get('consent') is True, 'trend_ids': trend_ids, 'pace': pace or None}


def validate_motion(body):
    """Validate a motion request (text only; see studio.motion.validate_spec)."""
    if not isinstance(body, dict):
        raise ApiError('Motion spec must be an object')
    validate = lazy('motion', 'validate_spec', 'Motion mode')
    try:
        spec = validate({k: v for k, v in body.items() if k != 'mode'})
    except ValueError as ex:
        raise ApiError(safe_error(ex)) from None
    return {'mode': 'motion', 'quality': spec['quality'], 'format': spec['format'], 'style': 'poster-motion',
            'language': spec['language'], 'files': [], 'motion': spec}


def start_job(request):
    create = lazy('jobs', 'create', 'Jobs')
    lazy('render', 'render_timeline', 'Rendering')
    if not (e.ROOT / 'studio' / 'worker.py').is_file():
        raise ApiError('Worker not available yet', 503)
    with LOCK:
        if len(QUEUE) >= QUEUE_LIMIT:
            raise ApiError(f'The render queue is full ({QUEUE_LIMIT} jobs)', 409)
        job = create(request)
        return {'job': job, 'queued': submit(job, request['mode'])}


def new_project(body):
    files = _files(body)
    fmt = body.get('format', '9:16')
    style = _style(body.get('style', 'auto'))
    style = 'talking-head' if style == 'auto' else style
    language = body.get('language', 'uz')
    if fmt not in T.FORMATS or language not in ('uz', 'en', 'ru', 'auto'):
        raise ApiError('Invalid format or language')
    actor = {'origin': 'user', 'agent': 'operator'}
    try:
        create = lazy('jobs', 'create', 'Jobs')
        job = create({'mode': 'render', 'files': files, 'format': fmt, 'style': style, 'language': language, 'quality': 'preview'})
    except ApiError:
        job = e.new_job()
        e.job_dir(job)
    T.create(job, T.empty(job, fmt, style, language), actor)
    used, skipped = 0.0, []
    for name in files:
        p = T.media_path(name, ('video', 'audio', 'image'))
        kind = media_kind(p)
        try:
            if kind == 'video':
                length = min(T.media_info(name)['duration'], T.MAX_DURATION - used)
                length = math.floor(length * 1000) / 1000
                T.apply_op(job, {'op': 'add_clip', 'file': name, 'in': 0, 'out': length}, actor)
                used += length
            elif kind == 'audio':
                length = math.floor(min(T.media_info(name, ('audio',))['duration'], T.MAX_DURATION) * 1000) / 1000
                T.apply_op(job, {'op': 'add_audio', 'file': name, 'in': 0, 'out': length, 'start': 0}, actor)
            else:
                T.apply_op(job, {'op': 'add_overlay', 'file': name, 'out': 3, 'start': 0, 'layout': 'pip-tr'}, actor)
        except ValueError as ex:
            skipped.append({'file': name, 'reason': safe_error(ex)})
    return {'job': job, 'timeline': T.load(job), 'skipped': skipped}


def apply_operation(job, body):
    job_path(job)
    if not isinstance(body, dict):
        raise ApiError('Operation must be an object')
    op = {k: v for k, v in body.items() if not str(k).startswith('_')}
    with LOCK:
        if worker_running(job) and ACTIVE_MODE in ('auto', 'claude', 'motion'):
            raise ApiError('Agents or the assembler are editing this project right now. Edit after the run finishes.', 409)
        try:
            tl, event = T.apply_op(job, op, {'origin': 'user', 'agent': 'operator'})
        except KeyError as ex:
            raise ApiError(f'Missing field: {str(ex.args[0])[:40]}') from None
        except (TypeError, AttributeError):
            raise ApiError('Malformed operation') from None
    return {'timeline': tl, 'event': event}


def request_render(job, body):
    job_path(job)
    quality = body.get('quality', 'preview')
    encoder = body.get('encoder', 'auto')
    if quality not in ('preview', 'full') or encoder not in ('auto', 'cpu', 'nvenc', 'vaapi', 'qsv'):
        raise ApiError('Invalid quality or encoder')
    lazy('render', 'render_timeline', 'Rendering')
    tl = T.load(job)
    if not (tl['tracks']['video']):
        raise ApiError('Add at least one clip to V1 before rendering')
    request = {'mode': 'render', 'quality': quality, 'encoder': encoder, 'format': tl['format'], 'style': tl['style'],
               'files': sorted({c['file'] for c in tl['tracks']['video']})}
    with LOCK:
        if worker_running(job) or queue_position(job):
            raise ApiError('This project is already rendering or waiting in the queue', 409)
        set_request = optional_attr('jobs', 'set_request')
        if set_request:
            set_request(job, request)
        else:
            (e.job_dir(job) / 'request.json').write_text(json.dumps(request, ensure_ascii=False), encoding='utf-8')
        system_event(job, 'job.queued', f'{quality.title()} render queued')
        return {'job': job, 'queued': submit(job, 'render')}


def optional_attr(module, attr):
    try:
        return lazy(module, attr, module)
    except ApiError:
        return None


def cancel(body):
    with LOCK:
        job = body.get('job')
        waiting = queue_position(job)
        if waiting:
            del QUEUE[waiting - 1]
            set_status(job, 'cancelled')
            system_event(job, 'job.cancelled', 'Removed from the render queue')
            return {'ok': True}
        if job != ACTIVE or not worker_running():
            raise ApiError('No running job to stop', 409)
        CANCELLED.add(job)
        try:
            os.killpg(PROC.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        proc = PROC

    def escalate():
        try:
            proc.wait(8)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    threading.Thread(target=escalate, daemon=True).start()
    return {'ok': True}


def resume(job):
    job_path(job)
    resumable = lazy('jobs', 'resumable', 'Jobs')
    with LOCK:
        if worker_running(job) or queue_position(job):
            raise ApiError('This project is already rendering or waiting in the queue', 409)
        if not resumable(job):
            raise ApiError('This job cannot be resumed', 409)
        request = read_json(e.PROJECTS / job / 'request.json', {}) or {}
        return {'job': job, 'queued': submit(job, request.get('mode', 'render'), resume=True)}


# --------------------------------------------------------------------------- library (brand, templates, trends)

def library(module, attr, feature, *args, **kwargs):
    fn = lazy(module, attr, feature)
    try:
        return fn(*args, **kwargs)
    except FileNotFoundError:
        raise ApiError(f'{feature}: not found', 404) from None
    except (KeyError, TypeError, AttributeError) as ex:
        raise ApiError(f'{feature}: invalid request ({str(ex)[:80]})') from None


# --------------------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = 'VIDROK'
    sys_version = ''

    def log_message(self, *args):
        pass

    # -- security ------------------------------------------------------------

    def local(self) -> bool:
        port = self.server.server_port
        host = self.headers.get('Host', '')
        allowed = {f'127.0.0.1:{port}', f'localhost:{port}'}
        if os.environ.get('ZIMI_CONTAINER') == '1':
            # Container port may be published on a different loopback port.
            if re.fullmatch(r'(127\.0\.0\.1|localhost):\d{1,5}', host):
                allowed.add(host)
        if os.environ.get('ZIMI_ALLOW_LAN') == '1':
            # IP-literal hosts are not subject to DNS rebinding.
            if re.fullmatch(rf'(\d{{1,3}}\.){{3}}\d{{1,3}}:{port}', host):
                allowed.add(host)
        origin = self.headers.get('Origin', '')
        if host not in allowed or origin not in ('', f'http://{host}'):
            return False
        if self.headers.get('Sec-Fetch-Site', '') not in ('cross-site', 'same-site'):
            return True
        # A top-level navigation to the app shell (a link from elsewhere, or a browser extension opening the
        # tab) is safe: another site cannot read the response. APIs, media and outputs stay same-origin only.
        return (self.command == 'GET' and urlparse(self.path).path == '/'
                and self.headers.get('Sec-Fetch-Mode') == 'navigate' and self.headers.get('Sec-Fetch-Dest') == 'document')

    def common_headers(self, content, status=200, length=None):
        self.send_response(status)
        self.send_header('Content-Type', content)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        if content.startswith('text/html'):
            self.send_header('Content-Security-Policy', CSP)
        if length is not None:
            self.send_header('Content-Length', str(length))

    def json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.common_headers('application/json', status, len(body))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def fail(self, ex):
        if isinstance(ex, ApiError):
            status = ex.status
        elif isinstance(ex, FileNotFoundError):
            status, ex = 404, 'Not found'
        elif isinstance(ex, (ValueError, KeyError)):
            status = 400
            if isinstance(ex, KeyError):
                ex = f'Missing field: {ex.args[0]}'
        else:
            status = 500
            if os.environ.get('ZIMI_DEBUG') == '1':
                import traceback
                traceback.print_exc()
            ex = f'{type(ex).__name__}: {ex}'
        self.json({'error': safe_error(ex)}, status)

    def serve_file(self, p: Path, download=False):
        if p.is_symlink() or not p.is_file():
            return self.json({'error': 'Not found'}, 404)
        size = p.stat().st_size
        start, end, status = 0, size - 1, 200
        m = re.fullmatch(r'bytes=(\d*)-(\d*)', self.headers.get('Range', ''))
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(size - 1, int(m.group(2) or end))
            else:
                start = max(0, size - int(m.group(2)))
            status = 206
            if start > end or start >= size:
                self.common_headers('text/plain', 416, 0)
                self.send_header('Content-Range', f'bytes */{size}')
                return self.end_headers()
        ctype = TYPES.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0] or 'application/octet-stream'
        self.common_headers(ctype, status, max(0, end - start + 1))
        self.send_header('Accept-Ranges', 'bytes')
        if status == 206:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        if download:
            self.send_header('Content-Disposition', f'attachment; filename="{p.name}"')
        self.end_headers()
        if self.command == 'HEAD':
            return
        with p.open('rb') as f:
            f.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                block = f.read(min(65536, remaining))
                if not block:
                    break
                self.wfile.write(block)
                remaining -= len(block)

    # -- GET -------------------------------------------------------------------

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            if not self.local():
                return self.json({'error': 'Local access only'}, 403)
            url = urlparse(self.path)
            path = url.path
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            if not path.startswith('/api/') and not path.startswith('/output/'):
                return self.static(path)
            if path.startswith('/output/'):
                name = unquote(path[len('/output/'):])
                if not OUTPUT_RE.fullmatch(name):
                    raise ApiError('Invalid output name')
                return self.serve_file(e.OUTPUT / name, download='download' in query)
            self.api_get(path, query)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as ex:
            self.fail(ex)

    def static(self, path):
        if path in ('/', '/index.html'):
            return self.serve_file(e.ROOT / 'web' / 'index.html')
        if re.fullmatch(r'/(js|css)/[a-z0-9_-]+\.(js|css)', path):
            return self.serve_file(e.ROOT / 'web' / path[1:])
        if re.fullmatch(r'/img/[a-z0-9_-]+\.svg', path):
            return self.serve_file(e.ROOT / 'web' / path[1:])
        if path == '/favicon.ico':
            return self.serve_file(e.ROOT / 'web' / 'img' / 'favicon.svg')
        self.json({'error': 'Not found'}, 404)

    def api_get(self, path, query):
        def match(pattern):
            return re.fullmatch(pattern, path)

        if path == '/api/health':
            return self.json({'ok': True, 'app': 'zimi-studio-pro', 'name': 'VIDROK', 'version': __version__, 'busy': ACTIVE if worker_running() else None})
        if path == '/api/capabilities':
            return self.json(capabilities())
        if path == '/api/styles':
            return self.json(list_styles())
        if path == '/api/media':
            return self.json(media_list())
        if m := match(r'/api/media/([^/]+)/analysis'):
            status, data = analysis(unquote(m[1]))
            return self.json(data, status)
        if m := match(r'/api/media/([^/]+)/waveform'):
            return self.json(waveform(unquote(m[1])))
        if m := match(r'/api/media/([^/]+)/thumbs'):
            return self.serve_file(thumbs(unquote(m[1]), int(query.get('n', '8'))))
        if m := match(r'/api/source/([^/]+)'):
            return self.serve_file(media_file(unquote(m[1])))
        if path == '/api/jobs':
            return self.json(job_list())
        if m := match(r'/api/jobs/([^/]+)'):
            return self.json(job_detail(m[1]))
        if m := match(r'/api/timeline/([^/]+)'):
            job_path(m[1])
            if not (e.PROJECTS / m[1] / 'timeline.json').is_file():
                raise ApiError('Project has no timeline yet', 404)
            return self.json(T.load(m[1]))
        if m := match(r'/api/events/([^/]+)'):
            j = job_path(m[1])
            offset = max(0, int(query.get('offset', '0')))
            lines = self.event_lines(j / 'events.jsonl')
            rows = [r for r in (self.parse_line(x) for x in lines[offset:]) if r is not None]
            return self.json({'events': rows, 'offset': max(offset, len(lines))})
        if m := match(r'/api/stream/([^/]+)'):
            return self.stream(m[1], query)
        if m := match(r'/api/segment/([^/]+)/([^/]+)'):
            j = job_path(m[1])
            name = unquote(m[2])
            if not SEGMENT_RE.fullmatch(name) or '..' in name or (j / 'segments').is_symlink():
                raise ApiError('Invalid segment name')
            return self.serve_file(j / 'segments' / name)
        if m := match(r'/api/frame/([^/]+)'):
            return self.frame(m[1], query)
        if path == '/api/brands':
            return self.json(library('brand', 'list_brands', 'Brand kits'))
        if m := match(rf'/api/brands/({ID_RE})'):
            return self.json(library('brand', 'get_brand', 'Brand kits', m[1]))
        if path == '/api/templates':
            return self.json(library('brand', 'list_templates', 'Templates'))
        if path == '/api/trends':
            return self.json(library('trends', 'list_reports', 'Trends'))
        if m := match(rf'/api/trends/({ID_RE})'):
            return self.json(library('trends', 'get_report', 'Trends', m[1]))
        if m := match(rf'/api/trends/({ID_RE})/markdown'):
            text = str(library('trends', 'export_markdown', 'Trends', m[1])).encode()
            self.common_headers('text/plain; charset=utf-8', 200, len(text))
            self.end_headers()
            return self.wfile.write(text)
        self.json({'error': 'Unknown endpoint'}, 404)

    def frame(self, job, query):
        job_path(job)
        render_frame = lazy('render', 'render_frame', 'Accurate frame')
        t = float(query.get('t', '0'))
        quality = query.get('q', 'preview')
        if not math.isfinite(t) or not 0 <= t <= T.MAX_DURATION or quality not in ('preview', 'full'):
            raise ApiError('Invalid frame time or quality')
        with FFMPEG_SLOTS:
            out = Path(render_frame(job, t, quality))
        if not out.resolve().is_relative_to(e.ROOT.resolve()) and not out.resolve().is_relative_to(e.PROJECTS.resolve()):
            raise ApiError('Invalid frame output', 500)
        self.serve_file(out)

    # -- events --------------------------------------------------------------

    @staticmethod
    def event_lines(path):
        if not path.is_file():
            return []
        data = path.read_bytes()
        end = data.rfind(b'\n')
        return data[:end].split(b'\n') if end >= 0 else []

    @staticmethod
    def parse_line(line):
        try:
            return public_event(json.loads(line))
        except ValueError:
            return None

    def stream(self, job, query):
        j = job_path(job)
        last = self.headers.get('Last-Event-ID', '') or query.get('offset', '0')
        offset = int(last) if last.isdigit() else 0
        self.common_headers('text/event-stream; charset=utf-8')
        self.end_headers()
        self.close_connection = True
        if self.command == 'HEAD':
            return
        path = j / 'events.jsonl'
        position, index, buffer = 0, 0, b''
        terminal_at = None
        beat = time.monotonic()
        stop = getattr(self.server, 'stopping', None)
        self.wfile.write(b'retry: 2000\n\n')
        self.wfile.flush()
        while not (stop and stop.is_set()):
            chunk = b''
            if path.is_file():
                size = path.stat().st_size
                if size < position:
                    position, index, buffer = 0, 0, b''
                if size > position:
                    with path.open('rb') as f:
                        f.seek(position)
                        chunk = f.read(1 << 20)
                        position = f.tell()
            if chunk:
                *lines, buffer = (buffer + chunk).split(b'\n')
                out = []
                for line in lines:
                    index += 1
                    if index <= offset:
                        row = None
                    else:
                        row = self.parse_line(line)
                    if row is None:
                        continue
                    out.append(f'id: {index}\ndata: {json.dumps(row, ensure_ascii=False)}\n\n')
                    terminal_at = time.monotonic() if row.get('action') in TERMINAL else None
                if out:
                    self.wfile.write(''.join(out).encode())
                    self.wfile.flush()
                    beat = time.monotonic()
                continue
            now = time.monotonic()
            if terminal_at and now - terminal_at >= 2 and not worker_running(job) and not queue_position(job):
                self.wfile.write(f'event: end\nid: {index}\ndata: {{}}\n\n'.encode())
                self.wfile.flush()
                return
            if now - beat >= 15:
                self.wfile.write(b': heartbeat\n\n')
                self.wfile.flush()
                beat = now
            time.sleep(0.2)

    # -- POST --------------------------------------------------------------------

    def body_length(self, limit, label='Request'):
        try:
            n = int(self.headers.get('Content-Length', ''))
        except ValueError:
            raise ApiError('Content-Length required', 411) from None
        if n <= 0:
            raise ApiError(f'{label} is empty')
        if n > limit:
            self.drain(min(n, 8 * 1024 * 1024))
            raise ApiError(f'{label} is too large (limit {limit // (1024 * 1024)} MB)', 413)
        return n

    def drain(self, n):
        self.connection.settimeout(5)
        try:
            while n > 0:
                block = self.rfile.read(min(65536, n))
                if not block:
                    break
                n -= len(block)
        except OSError:
            pass

    def read_body(self):
        n = self.body_length(MAX_JSON)
        try:
            body = json.loads(self.rfile.read(n))
        except ValueError:
            raise ApiError('Body must be JSON') from None
        if not isinstance(body, dict):
            raise ApiError('Body must be a JSON object')
        return body

    def receive_file(self, target: Path, limit, label):
        """Stream the raw request body into a new file (exclusive create)."""
        n = self.body_length(limit, label)
        try:
            f = target.open('xb')
        except FileExistsError:
            self.drain(min(n, 8 * 1024 * 1024))
            raise ApiError('A file with that name already exists', 409) from None
        try:
            with f:
                remaining = n
                while remaining:
                    block = self.rfile.read(min(65536, remaining))
                    if not block:
                        raise ApiError('Incomplete upload')
                    f.write(block)
                    remaining -= len(block)
        except Exception:
            target.unlink(missing_ok=True)
            raise

    def upload(self, query):
        name = e.safe_name(query.get('name', ''))
        target = e.INPUT / name
        kind = media_kind(target)
        if not kind:
            raise ApiError('Unsupported file type')
        e.INPUT.mkdir(exist_ok=True)
        self.receive_file(target, MAX_VIDEO if kind == 'video' else MAX_OTHER, 'File')
        try:
            meta = dict(T.media_info(name, (kind,)))
            if kind == 'image':
                thumbs(name, 1)  # proves the image decodes
                meta['duration'] = None
        except Exception:
            target.unlink(missing_ok=True)
            raise ApiError('The file could not be read as media') from None
        meta.update(name=name, kind=kind, size=target.stat().st_size)
        return meta

    def binary_asset(self, limit, label):
        """Brand logo / font: the raw request body, bounded, held in memory."""
        n = self.body_length(limit, label)
        data = self.rfile.read(n)
        if len(data) != n:
            raise ApiError('Incomplete upload')
        return data

    def do_POST(self):
        try:
            if not self.local():
                return self.json({'error': 'Local access only'}, 403)
            url = urlparse(self.path)
            path = url.path
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            self.api_post(path, query)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as ex:
            self.fail(ex)

    def api_post(self, path, query):
        def match(pattern):
            return re.fullmatch(pattern, path)

        if path == '/api/upload':
            return self.json(self.upload(query), 201)
        if m := match(rf'/api/brands/({ID_RE})/logo'):
            data = self.binary_asset(5 * 1024 * 1024, 'Logo')
            return self.json(library('brand', 'set_logo', 'Brand kits', m[1], data))
        if m := match(rf'/api/brands/({ID_RE})/font'):
            data = self.binary_asset(10 * 1024 * 1024, 'Font')
            return self.json(library('brand', 'add_font', 'Brand kits', m[1], str(query.get('name', 'font.ttf')), data))
        # Everything below is JSON. Requiring the JSON media type forces a CORS preflight for other sites.
        if self.headers.get('Content-Type', '').split(';')[0].strip() != 'application/json':
            raise ApiError('Content-Type must be application/json', 415)
        body = self.read_body()
        if path == '/api/projects':
            return self.json(new_project(body), 201)
        if m := match(r'/api/op/([^/]+)'):
            return self.json(apply_operation(m[1], body))
        if m := match(r'/api/render/([^/]+)'):
            return self.json(request_render(m[1], body), 202)
        if path == '/api/assemble':
            return self.json(start_job(validate_request(body)), 202)
        if path == '/api/motion':
            return self.json(start_job(validate_motion(body)), 202)
        if path == '/api/cancel':
            return self.json(cancel(body))
        if m := match(r'/api/resume/([^/]+)'):
            return self.json(resume(m[1]), 202)
        if path == '/api/brands':
            return self.json(library('brand', 'create_brand', 'Brand kits', body), 201)
        if m := match(rf'/api/brands/({ID_RE})'):
            return self.json(library('brand', 'update_brand', 'Brand kits', m[1], body))
        if path == '/api/templates':
            job = str(body.get('job', ''))
            job_path(job)
            tl = T.load(job)
            return self.json(library('brand', 'save_template_from_timeline', 'Templates', tl, str(body.get('name', ''))[:80]), 201)
        if m := match(rf'/api/templates/({ID_RE})/apply'):
            job = str(body.get('job', ''))
            job_path(job)
            values = body.get('values') or {}
            if not isinstance(values, dict):
                raise ApiError('values must be an object')
            if worker_running(job):
                raise ApiError('This project is being edited by a running job', 409)
            result = library('brand', 'apply_template', 'Templates', job, m[1],
                             {'origin': 'user', 'agent': 'operator'}, values)
            return self.json({'timeline': T.load(job), 'applied': result.get('applied'), 'skipped': result.get('skipped', [])})
        if path == '/api/trends':
            fields = [body.get(k, '') for k in ('niche', 'country', 'language', 'audience')]
            return self.json(library('trends', 'create_report', 'Trends', *fields), 201)
        if m := match(rf'/api/trends/({ID_RE})/evidence'):
            return self.json(library('trends', 'add_evidence', 'Trends', m[1], body), 201)
        self.json({'error': 'Unknown endpoint'}, 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address):
        self.stopping = threading.Event()
        super().__init__(address, Handler)

    def shutdown(self):
        self.stopping.set()
        super().shutdown()


def resolve_host(host=None) -> str:
    """Loopback unless the operator explicitly opted into container or LAN exposure."""
    exposed = os.environ.get('ZIMI_CONTAINER') == '1' or os.environ.get('ZIMI_ALLOW_LAN') == '1'
    if host is None:
        return '0.0.0.0' if os.environ.get('ZIMI_CONTAINER') == '1' else '127.0.0.1'
    if host not in ('127.0.0.1', 'localhost') and not exposed:
        raise ValueError('Refusing a non-loopback bind. Set ZIMI_ALLOW_LAN=1 to expose the editor on your network.')
    return host


def make_server(port=8765, host=None):
    return Server((resolve_host(host), port))


def serve(port=8765, host=None):
    STOPPING.clear()
    server = make_server(port, host)
    recover = optional_attr('jobs', 'recover_on_startup')
    if recover:
        try:
            recover()
        except Exception as ex:
            print(f'Job recovery failed: {safe_error(ex)}', file=sys.stderr)
    print(f'VIDROK: http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stopping.set()
        STOPPING.set()
        if worker_running():
            os.killpg(PROC.pid, signal.SIGTERM)
        server.server_close()


if __name__ == '__main__':
    serve()
