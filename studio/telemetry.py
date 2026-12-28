"""Claude Code lifecycle hook -> sanitized event log.

Never records prompts, tool responses, errors, transcript paths, assistant messages or
secrets. Arguments are recorded only for this project's own ``mcp__zimi__*`` tools and only
for whitelisted keys. The hook must never fail or block Claude Code: it always exits 0.

With ``ZIMI_EVENT_FILE`` (headless bridge) records go to that job. Without it (interactive
``claude`` in this folder) they are spooled per Claude session under ``projects/.sessions``
until the ``zimi`` MCP server binds the session to a job; see docs/AGENT_TELEMETRY.md.
Runs on a plain system python3: standard library only.
"""
import contextlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None

PROJECTS = Path(__file__).resolve().parents[1] / 'projects'
SESSION_RE = re.compile(r'[A-Za-z0-9_-]{1,100}')
JOB_RE = re.compile(r'[a-f0-9]{12}')
PENDING_MAX = 256 * 1024
ACTORS_MAX = 512 * 1024
STALE_SECONDS = 24 * 3600

SAFE = re.compile(r'^[a-zA-Z0-9_:.-]{1,100}$')
ZIMI_PREFIX = 'mcp__zimi__'
ACTIONS = {
    'SubagentStart': 'agent.started', 'SubagentStop': 'agent.finished',
    'PreToolUse': 'tool.started', 'PostToolUse': 'tool.finished', 'PostToolUseFailure': 'tool.failed',
    'SessionStart': 'session.started', 'SessionEnd': 'session.finished',
    'Stop': 'session.stop', 'Notification': 'session.notification',
}
# Keys of zimi tool arguments that may be logged. Everything else is dropped.
ARG_KEYS = frozenset((
    'id', 'file', 'in', 'out', 'index', 'at', 'start', 'end', 'count', 'width', 'duration', 'speed', 'from', 'to', 'type',
    'effect', 'prop', 'mode', 'x', 'y', 'fit', 'volume', 'mute', 'text', 'preset', 'position', 'layout', 'role',
    'fade_in', 'fade_out', 'style', 'format', 'language', 'caption_style', 'brand', 'target_lufs', 'denoise',
    'duck', 'voice', 'smooth', 'strength', 'lead', 'tail', 'color', 'similarity', 'blend', 'hook', 'post_caption', 'cta', 'cover_text', 'cover_time', 'notes',
))
TEXT_MAX = 80


def clean(value, default):
    return value if isinstance(value, str) and SAFE.fullmatch(value) else default


def clean_text(value, limit=TEXT_MAX):
    return ''.join(c for c in str(value)[:limit * 4] if c.isprintable())[:limit]


def sanitize_args(args):
    out = {}
    if not isinstance(args, dict):
        return out
    for key, value in args.items():
        if key in ('items', 'keys'):
            if isinstance(value, list):
                out[key + '_count'] = len(value)
        elif key not in ARG_KEYS:
            continue
        elif value is None or isinstance(value, bool):
            out[key] = value
        elif isinstance(value, (int, float)):
            if math.isfinite(value):
                out[key] = round(value, 3)
        elif isinstance(value, str):
            out[key] = clean_text(value)
    return out


def hook_record(payload):
    if not isinstance(payload, dict):
        return None
    name = payload.get('hook_event_name')
    if not isinstance(name, str) or name not in ACTIONS:
        return None
    agent_type = clean(payload.get('agent_type'), '')
    actor = agent_type or 'director'
    tool = clean(payload.get('tool_name'), '')
    record = {'time': time.time(), 'origin': 'claude', 'agent': actor, 'agent_id': clean(payload.get('agent_id'), 'main'),
              'action': ACTIONS[name], 'tool': tool, 'message': name + (f' · {tool}' if tool else '')}
    if agent_type:
        record['agent_type'] = agent_type
    tool_use_id = clean(payload.get('tool_use_id'), '')
    if tool_use_id:
        record['tool_use_id'] = tool_use_id
    duration = payload.get('duration_ms')
    if isinstance(duration, (int, float)) and not isinstance(duration, bool) and math.isfinite(duration):
        record['duration_ms'] = int(duration)
    if name == 'Notification':
        record['notification_type'] = clean(payload.get('notification_type'), 'unknown')
    if tool.startswith(ZIMI_PREFIX):
        record['args'] = sanitize_args(payload.get('tool_input'))
    return record


def append(path, record):
    data = (json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n').encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def event_path(value):
    """Accept only <...>/projects/<12 hex>/events.jsonl with no symlinked parts."""
    if not value:
        return None
    p = Path(value)
    if (p.name != 'events.jsonl' or not re.fullmatch(r'[a-f0-9]{12}', p.parent.name)
            or p.parent.parent.name != 'projects'
            or p.is_symlink() or p.parent.is_symlink() or p.parent.parent.is_symlink()):
        return None
    return p


def actor_record(payload):
    """Identity of the agent about to call a zimi MCP tool; consumed by studio.mcp_server."""
    if not isinstance(payload, dict) or payload.get('hook_event_name') != 'PreToolUse':
        return None
    tool = clean(payload.get('tool_name'), '')
    if not tool.startswith(ZIMI_PREFIX):
        return None
    return {'tool_use_id': clean(payload.get('tool_use_id'), ''), 'tool': tool[len(ZIMI_PREFIX):],
            'agent_id': clean(payload.get('agent_id'), 'main'),
            'agent_type': clean(payload.get('agent_type'), 'director'), 't': time.time()}


# --------------------------------------------------------------------------- interactive sessions

def session_dir(projects=None):
    """projects/.sessions, or None if anything on the way is a symlink."""
    projects = Path(projects or PROJECTS)
    d = projects / '.sessions'
    if projects.is_symlink() or d.is_symlink():
        return None
    d.mkdir(parents=True, exist_ok=True)
    return d


@contextlib.contextmanager
def _locked(d):
    fd = os.open(d / '.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        if fcntl:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def session_id(value):
    return value if isinstance(value, str) and SESSION_RE.fullmatch(value) else ''


def _job_events(projects, job):
    """events.jsonl of an existing job, or None."""
    if not isinstance(job, str) or not JOB_RE.fullmatch(job) or not (Path(projects) / job).is_dir():
        return None
    return event_path(str(Path(projects) / job / 'events.jsonl'))


def bound_job(d, sid):
    try:
        return json.loads((d / f'{sid}.json').read_text(encoding='utf-8'))['job']
    except (OSError, ValueError, KeyError, TypeError):
        return None


def bind(sid, job, projects=None):
    """Called by the MCP server: from now on this session's hook events belong to ``job``.

    Events the hooks really observed before the job was known are moved into its log with
    their original times.
    """
    projects = Path(projects or PROJECTS)
    d = session_dir(projects)
    target = _job_events(projects, job)
    if d is None or target is None or not session_id(sid):
        return
    with _locked(d):
        tmp = d / f'{sid}.{os.getpid()}.tmp'
        tmp.write_text(json.dumps({'job': job}), encoding='utf-8')
        os.replace(tmp, d / f'{sid}.json')
        pending = d / f'{sid}.pending.jsonl'
        if pending.is_file() and not pending.is_symlink():
            for line in pending.read_text(encoding='utf-8', errors='replace').splitlines():
                with contextlib.suppress(ValueError):
                    append(target, json.loads(line))
            pending.unlink()


def _prune(d):
    now = time.time()
    for p in d.iterdir():
        with contextlib.suppress(OSError):
            if p.name != '.lock' and now - p.lstat().st_mtime > STALE_SECONDS:
                p.unlink()
    with contextlib.suppress(OSError):
        if (d / 'actors.jsonl').stat().st_size > ACTORS_MAX:
            (d / 'actors.jsonl').unlink()


def interactive(payload, projects=None):
    """Hook handling when no job is known from the environment."""
    projects = Path(projects or PROJECTS)
    d = session_dir(projects)
    if d is None or not isinstance(payload, dict):
        return
    sid = session_id(payload.get('session_id'))
    actor = actor_record(payload)
    if actor:
        append(d / 'actors.jsonl', {**actor, 'session_id': sid})
    record = hook_record(payload)
    if record and sid:
        with _locked(d):
            target = _job_events(projects, bound_job(d, sid))
            pending = d / f'{sid}.pending.jsonl'
            if target:
                append(target, record)
            elif not pending.is_file() or pending.stat().st_size < PENDING_MAX:
                append(pending, record)
            if payload.get('hook_event_name') == 'SessionEnd':
                for p in (d / f'{sid}.json', pending):
                    p.unlink(missing_ok=True)
    if payload.get('hook_event_name') == 'SessionStart':
        _prune(d)


def main():
    try:
        # The destination comes from the environment or the server's binding, never from the hook payload.
        value = os.environ.get('ZIMI_EVENT_FILE', '')
        if not value:
            interactive(json.load(sys.stdin))
            return
        path = event_path(value)
        if path is None:
            return
        payload = json.load(sys.stdin)
        actor = actor_record(payload)
        if actor:
            append(path.with_name('actors.jsonl'), actor)
        record = hook_record(payload)
        if record:
            append(path, record)
    except Exception:  # a telemetry problem must never affect the Claude session
        pass


if __name__ == '__main__':
    main()
    sys.exit(0)
