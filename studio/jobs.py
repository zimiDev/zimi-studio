"""Job records: request.json + state.json per project, with crash recovery.

state.json: {job, status, stage, stages: {name: {status, ...info}}, pid, created, updated}
status: created | queued | running | done | failed | cancelled | interrupted
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import time
from pathlib import Path

from . import engine as e

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None

STAGES = ('analyze', 'plan', 'edit', 'render', 'qa', 'package')
STAGE_STATUSES = ('pending', 'running', 'done', 'failed', 'skipped', 'cancelled', 'interrupted')
STATUSES = ('created', 'queued', 'running', 'done', 'failed', 'cancelled', 'interrupted')
_LOCK = threading.RLock()


def _write(path: Path, data):
    tmp = path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


@contextlib.contextmanager
def _locked(job):
    """Serialise read-modify-write across the server and worker processes."""
    j = e.job_dir(job)
    with _LOCK:
        fd = os.open(j / '.state.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            if fcntl:
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield j
        finally:
            os.close(fd)


def _fresh(job, status):
    now = time.time()
    return {'job': job, 'status': status, 'stage': None, 'stages': {s: {'status': 'pending'} for s in STAGES},
            'pid': None, 'created': now, 'updated': now}


def _update(job, change):
    with _locked(job) as j:
        data = _read(j / 'state.json') or _fresh(job, 'created')
        change(data)
        data['updated'] = time.time()
        _write(j / 'state.json', data)
    return data


def _system(job, action, **extra):
    e.append_event(job, {'time': time.time(), 'origin': 'system', 'agent': 'director', 'agent_id': 'system',
                         'action': action, **extra})


def create(request, job=None) -> str:
    """Write request.json and state.json for a new job; returns the job id."""
    if not isinstance(request, dict):
        raise ValueError('Request must be an object')
    job = job or e.new_job()
    with _locked(job) as j:
        _write(j / 'request.json', request)
        _write(j / 'state.json', _fresh(job, 'created'))
    return job


def set_request(job, request):
    """Replace the request of an existing job and queue it again from the start."""
    with _locked(job) as j:
        old = _read(j / 'state.json')
        _write(j / 'request.json', request)
        data = _fresh(job, 'queued')
        if old:
            data['created'] = old.get('created', data['created'])
        _write(j / 'state.json', data)


def state(job):
    """The state dict, or None when the project has no job record."""
    return _read(e.job_dir(job) / 'state.json')


def set_stage(job, stage, status, **info):
    if stage not in STAGES:
        raise ValueError(f'Unknown stage {stage!r}')
    if status not in STAGE_STATUSES:
        raise ValueError(f'Unknown stage status {status!r}')

    def change(data):
        entry = {'status': status, 'time': time.time(), **info}
        data['stages'][stage] = entry
        data['stage'] = stage
        if status in ('failed', 'cancelled', 'interrupted'):
            data['status'] = status
        elif status == 'running':
            data['status'] = 'running'
    data = _update(job, change)
    _system(job, 'job.stage', stage=stage, status=status, message=f'{stage}: {status}')
    return data


def set_status(job, status, **info):
    if status not in STATUSES:
        raise ValueError(f'Unknown job status {status!r}')

    def change(data):
        data.update(info)
        data['status'] = status
    return _update(job, change)


def reset_stages(job):
    def change(data):
        data['stages'] = {s: {'status': 'pending'} for s in STAGES}
        data['stage'] = None
        data.pop('error', None)
    return _update(job, change)


def _jobs():
    if not e.PROJECTS.is_dir():
        return []
    return [p.name for p in e.PROJECTS.iterdir()
            if p.is_dir() and not p.is_symlink() and re.fullmatch(r'[a-f0-9]{12}', p.name)]


def list_jobs() -> list:
    """State dicts of all recorded jobs, most recently updated first."""
    rows = [s for s in (state(j) for j in _jobs()) if s]
    return sorted(rows, key=lambda s: -s.get('updated', 0))


def worker_alive(pid, job) -> bool:
    """True only if ``pid`` is a live process that is this job's worker (guards against pid reuse)."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False
    cmdline = Path(f'/proc/{pid}/cmdline')
    if not Path('/proc').is_dir():
        return True
    try:
        args = cmdline.read_bytes().split(b'\0')
    except OSError:
        return False
    return b'studio.worker' in args and job.encode() in args


def recover_on_startup() -> list:
    """Mark queued/running jobs without a live worker as interrupted. Returns their ids."""
    recovered = []
    for job in _jobs():
        data = state(job)
        if not data or data.get('status') not in ('queued', 'running') or worker_alive(data.get('pid'), job):
            continue

        def change(d):
            d['status'], d['pid'] = 'interrupted', None
            for entry in d['stages'].values():
                if entry.get('status') == 'running':
                    entry['status'] = 'interrupted'
        _update(job, change)
        _system(job, 'job.interrupted', stage=data.get('stage'), message='The worker stopped before finishing')
        recovered.append(job)
    return recovered


def resumable(job) -> bool:
    data = state(job)
    if not data or not (e.job_dir(job) / 'request.json').is_file():
        return False
    if data.get('status') in ('interrupted', 'failed', 'cancelled'):
        return not worker_alive(data.get('pid'), job)
    return False
