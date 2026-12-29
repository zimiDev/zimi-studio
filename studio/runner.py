"""Start and report on the render worker from outside the web server (MCP session tools, CLI).

Only one worker runs at a time. Liveness comes from the job records, so renders started by
the web UI are seen too.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import subprocess
import threading
import time

from . import engine as e
from . import jobs
from . import timeline
from .server import python_executable

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None

QUEUE_GRACE = 15  # seconds a queued job without a pid still counts as starting
DEFAULT_PORT = 8765


class RunnerError(ValueError):
    """Message is safe to show to a user or model."""


def _alive(state):
    if state.get('status') not in ('queued', 'running'):
        return False
    if jobs.worker_alive(state.get('pid'), state['job']):
        return True
    return state.get('pid') is None and state.get('status') == 'queued' and not state.get('waiting') and time.time() - state.get('updated', 0) < QUEUE_GRACE


def running_job():
    """Id of the job that has a live worker, or None."""
    return next((s['job'] for s in jobs.list_jobs() if _alive(s)), None)


@contextlib.contextmanager
def _start_lock():
    e.PROJECTS.mkdir(parents=True, exist_ok=True)
    fd = os.open(e.PROJECTS / '.render.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        if fcntl:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def queue(job, request):
    """Store a request for an existing job and mark it queued. Refuses while a worker is running."""
    busy = running_job()
    if busy:
        raise RunnerError(f'Another render is running (job {busy}). Wait for it with job_status, then try again.')
    jobs.set_request(job, request)
    jobs.set_status(job, 'queued', pid=None, queued_at=time.time())
    e.append_event(job, {'time': time.time(), 'origin': 'system', 'agent': 'director', 'agent_id': 'system',
                         'action': 'job.queued', 'message': f'{request["quality"].title()} {request["mode"]} queued'})


def spawn(job, **popen):
    """Run the normal worker process for a queued job; its log goes to projects/<job>/worker.log."""
    with (e.job_dir(job) / 'worker.log').open('a') as log:
        proc = subprocess.Popen([python_executable(), '-m', 'studio.worker', job], cwd=e.ROOT, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log, **popen)

    def set_pid(data):
        if data.get('status') == 'queued':
            data['pid'] = proc.pid
    jobs._update(job, set_pid)
    return proc


def render_request(job, quality):
    if not timeline.path(job).is_file():
        raise RunnerError('That project has no timeline')
    tl = timeline.load(job)
    if not tl['tracks']['video']:
        raise RunnerError('Add at least one clip to the video track before rendering')
    if quality not in ('preview', 'full'):
        raise RunnerError('quality must be preview or full')
    return {'mode': 'render', 'quality': quality, 'encoder': 'auto', 'format': tl['format'], 'style': tl['style'],
            'files': sorted({c['file'] for c in tl['tracks']['video']})}


def _reap(proc, job):
    code = proc.wait()
    if code and (jobs.state(job) or {}).get('status') in ('queued', 'running'):
        jobs.set_status(job, 'failed', pid=None, error=f'Worker exited with code {code}; see the project log')


def start(job, quality):
    """Render in the background. Returns immediately; the worker outlives the caller."""
    with _start_lock():
        queue(job, render_request(job, quality))
        proc = spawn(job, start_new_session=True)
    threading.Thread(target=_reap, args=(proc, job), daemon=True).start()
    return proc


def outputs(job):
    """[{name, path}] in output/, paths relative to the repository."""
    if not e.OUTPUT.is_dir():
        return []
    pattern = re.compile(re.escape(job) + r'(\.preview)?(\.qa)?\.[a-z0-9]+')
    return [{'name': p.name, 'path': f'output/{p.name}'} for p in sorted(e.OUTPUT.iterdir())
            if pattern.fullmatch(p.name) and p.is_file() and not p.is_symlink()]


def _progress(job):
    percent = None
    with contextlib.suppress(OSError):
        with (e.PROJECTS / job / 'events.jsonl').open(encoding='utf-8', errors='replace') as f:
            for line in f:
                with contextlib.suppress(ValueError):
                    r = json.loads(line)
                    if r.get('action') == 'job.queued':
                        percent = None
                    elif r.get('action') == 'render.progress':
                        percent = r.get('progress')
    return percent


def _qa(job, since):
    try:
        data = json.loads((e.OUTPUT / f'{job}.qa.json').read_text(encoding='utf-8'))
        if data.get('time', 0) < since:
            return None  # left over from an earlier render
        checks = data['checks']
        return {'pass': bool(data['pass']), 'file': data.get('file'), 'duration': data.get('duration'), 'lufs': data.get('lufs'),
                'failed': [k for k, c in checks.items() if not c.get('pass') and not c.get('warning')],
                'warnings': [k for k, c in checks.items() if not c.get('pass') and c.get('warning')]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def report(job):
    """Stage, progress and QA summary of one job."""
    state = jobs.state(job)
    if not state:
        return {'job': job, 'status': 'created', 'stage': None, 'progress': None, 'qa': None}
    status = state.get('status')
    waiting = status == 'queued' and state.get('waiting')      # held by the web server until its slot is free
    if status in ('queued', 'running') and not waiting and not _alive(state):
        state = jobs.state(job) or state  # it may have finished between the two reads
        status = state.get('status')
        if status in ('queued', 'running'):
            status = 'interrupted'
    out = {'job': job, 'status': status, 'stage': state.get('stage'),
           'stages': {k: v.get('status') for k, v in (state.get('stages') or {}).items()},
           'progress': _progress(job), 'output': None, 'qa': None}
    if state.get('error'):
        out['error'] = str(state['error']).replace(str(e.ROOT) + '/', '')[:300]
    if status == 'done' and state.get('output'):
        out['output'] = f'output/{state["output"]}'
    if status in ('done', 'failed'):
        out['qa'] = _qa(job, state.get('queued_at', 0))
    return out


def projects():
    """Summaries of recorded jobs, newest first."""
    rows = []
    for s in jobs.list_jobs():
        job = s['job']
        try:
            tl = json.loads(timeline.path(job).read_text(encoding='utf-8'))
            info = {'format': tl.get('format'), 'style': tl.get('style'), 'clips': len(tl['tracks']['video'])}
        except (OSError, ValueError, KeyError, TypeError):
            info = {'format': None, 'style': None, 'clips': 0}
        rows.append({'job': job, 'status': s.get('status'), **info,
                     'updated': time.strftime('%Y-%m-%d %H:%M', time.localtime(s.get('updated', 0))),
                     'outputs': [o['path'] for o in outputs(job) if o['name'].endswith('.mp4')]})
    return rows


def studio_url(job=None):
    try:
        port = int(os.environ.get('ZIMI_PORT') or DEFAULT_PORT)
    except ValueError:
        port = DEFAULT_PORT
    reachable = False
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=1.5)
    try:
        conn.request('GET', '/api/health')
        reachable = json.loads(conn.getresponse().read(4096)).get('app') == 'zimi-studio-pro'
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    result = {'url': f'http://127.0.0.1:{port}/?view=studio' + (f'#{job}' if job else ''), 'reachable': reachable}
    if not reachable:
        result['hint'] = 'The UI server is not running. The user can start it with ./start.sh in another terminal.'
    return result
