"""Canonical multi-track timeline and validated, versioned editing operations.

Every edit to a project -- from the browser (origin "user"), a Claude Code agent
through the local MCP server (origin "claude"), or the automatic assembler
(origin "stage") -- goes through ``apply_op``.  Each successful op is persisted
atomically, snapshotted for undo, and emitted as a ``timeline.op`` event that
carries the real actor identity.  The UI animates these events; nothing is
invented on the client.

Timeline schema ``zimi.timeline/1`` (all times in seconds):

    {
      "schema": "zimi.timeline/1", "version": 3, "format": "9:16", "fps": 30,
      "style": "talking-head", "language": "uz", "brand": null,
      "tracks": {
        "video":    [VideoItem],   # V1, magnetic: items play back to back
        "overlay":  [OverlayItem], # V2 B-roll / picture-in-picture, absolute start
        "text":     [TextItem],    # T1 titles, callouts, lower thirds, absolute start
        "captions": [CaptionItem], # S1 subtitles, absolute start/end, optional words
        "audio":    [AudioItem]    # A2 user-supplied music / voice-over, absolute start
      },
      "audio_master": {"target_lufs": -14.0, "denoise": false, "duck": true},
      "caption_style": null,       # caption animation preset id; null -> style default
      "meta": {"hook": "", "post_caption": "", "cta": "", "cover_time": null,
               "cover_text": "", "notes": "", "trend": null}
    }

VideoItem:   id, file, in, out, speed, ramp, fit, reframe, effect, keyframes,
             transition {type, duration}, volume, mute, origin; optional: smooth (interpolated slow
             motion), stabilize (0-1), freeze (seconds a single frame is held), lead / tail (seconds the
             sound starts before / runs past the picture: J and L cuts)
OverlayItem: id, file, in, out, start, layout (full|pip-tr|pip-br|pip-bl|pip-tl|split-top|split-bottom),
             keyframes, transition, volume (default 0), origin; optional: key {color, similarity, blend}
TextItem:    id, text, start, duration, preset, position (top|center|lower|bottom), origin
CaptionItem: id, start, end, text, words [{start, end, word}] (absolute), origin
AudioItem:   id, file, in, out, start, volume, role (music|voiceover|sfx), fade_in, fade_out, origin
"""
from __future__ import annotations

import contextlib
import copy
import json
import math
import os
import re
import secrets
import threading
import time
from pathlib import Path

from . import engine as e

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None

SCHEMA = 'zimi.timeline/1'
FORMATS = {'9:16': (1080, 1920), '16:9': (1920, 1080), '1:1': (1080, 1080), '4:5': (1080, 1350)}
AUDIO_EXT = {'.wav', '.mp3', '.m4a', '.aac', '.flac', '.ogg', '.opus'}
IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.webp'}
MAX_DURATION = 600.0
MAX_ITEMS = {'video': 200, 'overlay': 100, 'text': 120, 'captions': 1500, 'audio': 20}
LAYOUTS = ('full', 'pip-tr', 'pip-br', 'pip-bl', 'pip-tl', 'split-top', 'split-bottom')
POSITIONS = ('top', 'center', 'lower', 'bottom')
FITS = ('fill', 'fit')
REFRAME_MODES = ('center', 'auto', 'manual')
KEYFRAME_PROPS = {'scale': (0.5, 4.0), 'x': (-1.0, 1.0), 'y': (-1.0, 1.0), 'opacity': (0.0, 1.0), 'rotate': (-45.0, 45.0)}
EASINGS = ('linear', 'ease-in', 'ease-out', 'ease-in-out', 'hold')
ORIGINS = ('user', 'claude', 'stage')
AUDIO_ROLES = ('music', 'voiceover', 'sfx')
TEXT_LIMIT = 160
MAX_OFFSET = 5.0      # seconds of J/L cut
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class OpError(ValueError):
    """A rejected operation. The message is safe to show to the operator."""


# --------------------------------------------------------------------------- registries
# Effect, transition and text/caption preset ids are owned by the render package.  They are
# imported lazily so this module stays importable while the renderer is being developed.

def _registry():
    try:
        from .presets import EFFECT_IDS, TRANSITION_IDS, TEXT_PRESET_IDS, CAPTION_PRESET_IDS
    except ImportError:  # pragma: no cover - renderer not installed yet
        from .effects import EFFECTS, TRANSITIONS
        return set(EFFECTS), set(TRANSITIONS) | {'cut'}, {'title'}, {'clean'}
    return set(EFFECT_IDS), set(TRANSITION_IDS), set(TEXT_PRESET_IDS), set(CAPTION_PRESET_IDS)


# --------------------------------------------------------------------------- helpers

def _num(value, name, lo=None, hi=None):
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise OpError(f'{name} must be a number') from None
    if not math.isfinite(v):
        raise OpError(f'{name} must be finite')
    if lo is not None and v < lo - 1e-9:
        raise OpError(f'{name} must be ≥ {lo}')
    if hi is not None and v > hi + 1e-9:
        raise OpError(f'{name} must be ≤ {hi}')
    return round(v, 3)


def _text(value, name, limit=TEXT_LIMIT, allow_empty=False):
    if not isinstance(value, str):
        raise OpError(f'{name} must be text')
    v = ' '.join(value.replace('\r', ' ').split('\n')).strip() if '\n' not in value else value.replace('\r', '').strip()
    if not allow_empty and not v:
        raise OpError(f'{name} is empty')
    if len(v) > limit:
        raise OpError(f'{name} exceeds {limit} characters')
    if any(ord(c) < 32 and c != '\n' for c in v):
        raise OpError(f'{name} contains control characters')
    return v


def _choice(value, name, options):
    if value not in options:
        raise OpError(f'{name} must be one of: {", ".join(sorted(map(str, options)))}')
    return value


def new_id(prefix):
    return f'{prefix}_{secrets.token_hex(3)}'


def media_path(name, kinds=('video',)):
    """Resolve an operator-supplied media name inside input/ only."""
    name = e.safe_name(name)
    p = e.INPUT / name
    ext = p.suffix.lower()
    allowed = set()
    if 'video' in kinds:
        allowed |= e.VIDEO_EXT
    if 'audio' in kinds:
        allowed |= AUDIO_EXT
    if 'image' in kinds:
        allowed |= IMAGE_EXT
    if p.is_symlink() or not p.is_file() or ext not in allowed:
        raise OpError(f'Media not found or not allowed here: {name}')
    return p


_PROBE_CACHE: dict[tuple, dict] = {}


def media_info(name, kinds=('video',)):
    p = media_path(name, kinds)
    st = p.stat()
    key = (str(p), st.st_mtime_ns, st.st_size)
    if key not in _PROBE_CACHE:
        if p.suffix.lower() in IMAGE_EXT:
            _PROBE_CACHE[key] = {'name': p.name, 'duration': 3600.0, 'image': True, 'audio': False}
        elif p.suffix.lower() in AUDIO_EXT:
            r = json.loads(e.run(['ffprobe', '-v', 'error', '-show_format', '-of', 'json', p]).stdout)
            _PROBE_CACHE[key] = {'name': p.name, 'duration': float(r['format']['duration']), 'audio': True, 'image': False}
        else:
            info = e.probe(p)
            info['image'] = False
            _PROBE_CACHE[key] = info
    return _PROBE_CACHE[key]


def _range(name, a, b, kinds=('video',)):
    meta = media_info(name, kinds)
    a = _num(a, 'in', 0)
    b = _num(b, 'out', 0)
    if b - a < 0.1 - 1e-6:  # 1.2 - 1.1 is just under 0.1 in floating point
        raise OpError('Range must be at least 0.1 s')
    if b > meta['duration'] + 0.05:
        raise OpError(f'Range ends after the source ({meta["duration"]:.2f} s)')
    return a, min(b, round(meta['duration'], 3))


def item_duration(item):
    """Timeline duration of a V1 item after speed (ramps average their endpoints)."""
    if item.get('freeze'):
        return round(item['freeze'], 3)
    src = item['out'] - item['in']
    ramp = item.get('ramp')
    speed = (ramp['from'] + ramp['to']) / 2 if ramp else item.get('speed', 1.0)
    return round(src / speed, 3)


def video_layout(tl):
    """Absolute [start, end) of each V1 item. Transitions overlap the previous item."""
    t, out = 0.0, []
    for i, it in enumerate(tl['tracks']['video']):
        d = item_duration(it)
        tr = it.get('transition') or {'type': 'cut', 'duration': 0}
        overlap = tr['duration'] if i and tr['type'] != 'cut' else 0.0
        start = max(0.0, t - overlap)
        out.append((round(start, 3), round(start + d, 3)))
        t = start + d
    return out


def duration(tl):
    ends = [b for _, b in video_layout(tl)]
    for track in ('overlay', 'audio'):
        ends += [it['start'] + (it['out'] - it['in']) for it in tl['tracks'][track]]
    ends += [it['start'] + it['duration'] for it in tl['tracks']['text']]
    ends += [it['end'] for it in tl['tracks']['captions']]
    return round(max(ends, default=0.0), 3)


def find(tl, item_id):
    for track, items in tl['tracks'].items():
        for i, it in enumerate(items):
            if it.get('id') == item_id:
                return track, i, it
    raise OpError(f'No timeline item {item_id!r}')


# --------------------------------------------------------------------------- construction

def empty(job, fmt='9:16', style='talking-head', language='uz'):
    if fmt not in FORMATS:
        raise OpError('Unknown format')
    if style not in e.STYLES:
        raise OpError('Unknown style')
    return {
        'schema': SCHEMA, 'id': job, 'version': 0, 'format': fmt, 'fps': 30, 'style': style,
        'language': language, 'brand': None,
        'tracks': {'video': [], 'overlay': [], 'text': [], 'captions': [], 'audio': []},
        'audio_master': {'target_lufs': -14.0, 'denoise': False, 'duck': True},
        'caption_style': None,
        'meta': {'hook': '', 'post_caption': '', 'cta': '', 'cover_time': None, 'cover_text': '', 'notes': '', 'trend': None},
    }


def video_item(file, a, b, origin='user', **extra):
    it = {'id': new_id('v'), 'file': file, 'in': a, 'out': b, 'speed': 1.0, 'ramp': None, 'fit': None,
          'reframe': {'mode': 'center', 'x': 0.5, 'y': 0.5}, 'effect': 'none', 'keyframes': {},
          'transition': {'type': 'cut', 'duration': 0.0}, 'volume': 1.0, 'mute': False, 'origin': origin}
    it.update(extra)
    return it


def from_plan(job, plan):
    """Migrate a v0.2 edit plan (clips with relative captions) to a timeline."""
    tl = empty(job, plan.get('format', '9:16'), plan.get('style', 'talking-head'), plan.get('language', 'uz'))
    tr_map = {'cut': 'cut', 'fade-black': 'fadeblack', 'fade-white': 'fadewhite'}
    t = 0.0
    effects, transitions, _, _ = _registry()
    for c in plan['clips']:
        a = float(c['start'])
        b = a + float(c['duration'])
        it = video_item(c['file'], round(a, 3), round(b, 3), origin='stage')
        eff = c.get('effect', 'none')
        it['effect'] = eff if eff in effects else 'none'
        tr = tr_map.get(c.get('transition', 'cut'), 'cut')
        if tr != 'cut' and tr in transitions:
            it['transition'] = {'type': tr, 'duration': 0.3}
        tl['tracks']['video'].append(it)
        if c.get('title'):
            tl['tracks']['text'].append({'id': new_id('t'), 'text': str(c['title'])[:TEXT_LIMIT], 'start': round(t, 3),
                                         'duration': min(3.0, float(c['duration'])), 'preset': 'title', 'position': 'top', 'origin': 'stage'})
        for cap in c.get('captions', []):
            tl['tracks']['captions'].append({'id': new_id('c'), 'start': round(t + float(cap['start']), 3),
                                             'end': round(t + float(cap['end']), 3), 'text': cap['text'], 'words': [], 'origin': 'stage'})
        t += float(c['duration'])
    for k in ('post_caption', 'notes'):
        if plan.get(k):
            tl['meta'][k] = str(plan[k])
    return tl


# --------------------------------------------------------------------------- validation

def validate(tl):
    """Full structural validation of a timeline. Raises OpError on the first problem."""
    if tl.get('schema') != SCHEMA:
        raise OpError('Unsupported timeline schema')
    _choice(tl.get('format'), 'format', FORMATS)
    _choice(tl.get('style'), 'style', e.STYLES)
    effects, transitions, text_presets, caption_presets = _registry()
    tracks = tl.get('tracks')
    if not isinstance(tracks, dict) or set(tracks) != set(MAX_ITEMS):
        raise OpError('Timeline tracks are malformed')
    for name, limit in MAX_ITEMS.items():
        if not isinstance(tracks[name], list) or len(tracks[name]) > limit:
            raise OpError(f'Too many items on {name} track (max {limit})')
    ids = set()
    for track in tracks.values():
        for it in track:
            if not isinstance(it, dict) or not re.fullmatch(r'[a-z]_[0-9a-f]{6}', str(it.get('id', ''))) or it['id'] in ids:
                raise OpError('Timeline item ids are malformed or duplicated')
            ids.add(it['id'])
    for it in tracks['video']:
        _range(it['file'], it['in'], it['out'])
        if it.get('ramp'):
            _num(it['ramp']['from'], 'ramp.from', 0.25, 4)
            _num(it['ramp']['to'], 'ramp.to', 0.25, 4)
        else:
            _num(it.get('speed', 1.0), 'speed', 0.25, 4)
        if it.get('fit') is not None:
            _choice(it['fit'], 'fit', FITS)
        rf = it.get('reframe') or {}
        _choice(rf.get('mode', 'center'), 'reframe.mode', REFRAME_MODES)
        _num(rf.get('x', 0.5), 'reframe.x', 0, 1)
        _num(rf.get('y', 0.5), 'reframe.y', 0, 1)
        if rf.get('path') is not None:
            _path(rf['path'], MAX_DURATION)
        _choice(it.get('effect', 'none'), 'effect', effects)
        tr = it.get('transition') or {'type': 'cut', 'duration': 0}
        _choice(tr['type'], 'transition', transitions)
        _num(tr['duration'], 'transition.duration', 0, 2)
        if tr['type'] != 'cut' and tr['duration'] > item_duration(it) / 2:
            raise OpError('Transition longer than half the clip')
        _num(it.get('volume', 1.0), 'volume', 0, 2)
        _validate_keyframes(it.get('keyframes') or {}, item_duration(it))
        if it.get('freeze') is not None:
            _num(it['freeze'], 'freeze', 0.1, 30)
        if it.get('stabilize') is not None:
            _num(it['stabilize'], 'stabilize', 0, 1)
        for k in ('lead', 'tail'):
            _num(it.get(k, 0), k, 0, MAX_OFFSET)
    for it in tracks['overlay']:
        kinds = ('video', 'image')
        if media_info(it['file'], kinds).get('image'):
            _num(it['in'], 'in', 0)
            _num(it['out'], 'out', 0.1)
        else:
            _range(it['file'], it['in'], it['out'], kinds)
        _num(it['start'], 'start', 0, MAX_DURATION)
        _choice(it.get('layout', 'full'), 'layout', LAYOUTS)
        if it.get('key') is not None:
            _key(it['key'])
        _num(it.get('volume', 0.0), 'volume', 0, 2)
        _validate_keyframes(it.get('keyframes') or {}, it['out'] - it['in'])
    for it in tracks['text']:
        _text(it['text'], 'text')
        _num(it['start'], 'start', 0, MAX_DURATION)
        _num(it['duration'], 'duration', 0.2, 60)
        _choice(it.get('preset', 'title'), 'text preset', text_presets)
        _choice(it.get('position', 'top'), 'position', POSITIONS)
    last_end = 0.0
    for it in sorted(tracks['captions'], key=lambda c: c['start']):
        _text(it['text'], 'caption', 200)
        a = _num(it['start'], 'caption start', 0, MAX_DURATION)
        b = _num(it['end'], 'caption end', 0, MAX_DURATION)
        if b <= a or a < last_end - 0.02:
            raise OpError('Captions overlap or have non-positive length')
        last_end = b
        for w in it.get('words') or []:
            if not (a - 0.05 <= float(w['start']) <= float(w['end']) <= b + 0.05):
                raise OpError('Caption word timing outside caption')
    for it in tracks['audio']:
        _range(it['file'], it['in'], it['out'], ('audio', 'video'))
        _num(it['start'], 'start', 0, MAX_DURATION)
        _num(it.get('volume', 0.3), 'volume', 0, 2)
        _choice(it.get('role', 'music'), 'role', AUDIO_ROLES)
    if tl.get('caption_style') is not None:
        _choice(tl['caption_style'], 'caption style', caption_presets)
    am = tl.get('audio_master') or {}
    _num(am.get('target_lufs', -14), 'target_lufs', -24, -9)
    _sound(am.get('design'))
    if duration(tl) > MAX_DURATION:
        raise OpError(f'Timeline longer than {MAX_DURATION:.0f} s')
    return tl


def _validate_keyframes(kfs, length):
    if not isinstance(kfs, dict):
        raise OpError('keyframes must be an object')
    for prop, keys in kfs.items():
        if prop not in KEYFRAME_PROPS:
            raise OpError(f'Unknown keyframe property {prop}')
        lo, hi = KEYFRAME_PROPS[prop]
        if not isinstance(keys, list) or not 1 <= len(keys) <= 32:
            raise OpError('1–32 keyframes per property')
        prev = -1.0
        for k in keys:
            t = _num(k['t'], 'keyframe time', 0, length + 0.01)
            _num(k['v'], f'{prop} value', lo, hi)
            _choice(k.get('ease', 'ease-in-out'), 'easing', EASINGS)
            if t <= prev:
                raise OpError('Keyframe times must increase')
            prev = t


# --------------------------------------------------------------------------- persistence

@contextlib.contextmanager
def _lock(job):
    """Serialise edits of one project between threads and between processes.

    The web server, the worker and every MCP server are separate processes. A thread lock alone let two of them
    load the same version and overwrite each other's edit.
    """
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(job, threading.Lock())
    with lock:
        fd = os.open(e.job_dir(job) / '.timeline.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            if fcntl:
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def path(job):
    return e.job_dir(job) / 'timeline.json'


def load(job):
    p = path(job)
    if not p.is_file():
        raise OpError('Project has no timeline yet')
    return json.loads(p.read_text(encoding='utf-8'))


def _write_atomic(p: Path, data):
    tmp = p.with_name(p.name + f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, p)


def save(job, tl, actor=None, op=None):
    """Validate and persist a new version, keeping the previous one for undo."""
    validate(tl)
    j = e.job_dir(job)
    hist = j / 'history'
    hist.mkdir(exist_ok=True)
    p = path(job)
    if p.is_file():
        old = json.loads(p.read_text(encoding='utf-8'))
        _write_atomic(hist / f'v{old["version"]:05}.json', old)
    tl['version'] = int(tl.get('version', 0)) + 1
    tl['updated'] = time.time()
    _write_atomic(p, tl)
    # A fresh edit invalidates the redo stack.
    for f in hist.glob('redo-*.json'):
        f.unlink(missing_ok=True)
    return tl


def create(job, tl, actor):
    with _lock(job):
        tl['id'] = job
        tl['version'] = 0
        save(job, tl)
        _emit(job, actor, 'timeline.created', {'op': 'create'}, tl, None, 'Timeline created')
    return tl


# --------------------------------------------------------------------------- events

def _actor(actor):
    actor = dict(actor or {})
    origin = actor.get('origin', 'user')
    if origin not in ORIGINS:
        raise OpError('Unknown actor origin')
    agent = actor.get('agent') or ('operator' if origin == 'user' else 'director')
    if not re.fullmatch(r'[a-zA-Z0-9_.:-]{1,64}', agent):
        agent = 'agent'
    aid = actor.get('agent_id') or agent
    if not re.fullmatch(r'[a-zA-Z0-9_.:-]{1,100}', str(aid)):
        aid = agent
    return {'origin': origin, 'agent': agent, 'agent_id': aid}


def _emit(job, actor, action, op, tl, target, message):
    a = _actor(actor)
    rec = {'time': time.time(), **a, 'action': action, 'op': op, 'target': target,
           'version': tl['version'], 'message': message}
    e.append_event(job, rec)
    return rec


# --------------------------------------------------------------------------- operations

def apply_op(job, op, actor=None):
    """Apply one validated operation. Returns (timeline, event)."""
    if not isinstance(op, dict) or not isinstance(op.get('op'), str):
        raise OpError('Operation must be an object with an "op" name')
    name = op['op']
    handler = OPS.get(name)
    if handler is None:
        raise OpError(f'Unknown operation {name!r}')
    actor = _actor(actor)  # reject unknown origins before anything is written
    op = dict(op, _origin=actor['origin'])
    with _lock(job):
        if name in ('undo', 'redo'):
            tl, msg = handler(job)
            return tl, _emit(job, actor, 'timeline.op', {'op': name}, tl, None, msg)
        tl = load(job)
        work = copy.deepcopy(tl)
        try:
            target, msg, clean = handler(work, op)
        except KeyError as ex:
            raise OpError(f'Missing field {ex.args[0]!r} for {name}') from None
        except (TypeError, AttributeError):
            raise OpError(f'Malformed arguments for {name}') from None
        save(job, work)
        return work, _emit(job, actor, 'timeline.op', clean, work, target, msg)


def _video(tl, item_id):
    track, i, it = find(tl, item_id)
    if track != 'video':
        raise OpError('That operation applies to V1 clips only')
    return i, it


def op_add_clip(tl, op):
    a, b = _range(op['file'], op['in'], op['out'])
    items = tl['tracks']['video']
    idx = int(_num(op.get('index', len(items)), 'index', 0, len(items)))
    it = video_item(media_path(op['file']).name, a, b, origin=op.get('_origin', 'user'))
    items.insert(idx, it)
    return it['id'], f'Added {it["file"]} {a:.2f}–{b:.2f}s at position {idx + 1}', {'op': 'add_clip', 'file': it['file'], 'in': a, 'out': b, 'index': idx, 'id': it['id']}


def op_trim_clip(tl, op):
    track, _, it = find(tl, op['id'])
    if track not in ('video', 'overlay', 'audio'):
        raise OpError('Only media items can be trimmed')
    a = op.get('in', it['in'])
    b = op.get('out', it['out'])
    kinds = ('video',) if track == 'video' else ('video', 'image') if track == 'overlay' else ('audio', 'video')
    if track == 'overlay' and media_info(it['file'], kinds).get('image'):
        a, b = _num(a, 'in', 0), _num(b, 'out', 0.1)
        if b - a < 0.1:
            raise OpError('Range must be at least 0.1 s')
    else:
        a, b = _range(it['file'], a, b, kinds)
    it['in'], it['out'] = a, b
    if track == 'video':           # crop path times belong to the old in point
        (it.get('reframe') or {}).pop('path', None)
    return it['id'], f'Trimmed to {a:.2f}–{b:.2f}s', {'op': 'trim_clip', 'id': it['id'], 'in': a, 'out': b}


def op_move_clip(tl, op):
    track, i, it = find(tl, op['id'])
    if track == 'video':
        items = tl['tracks']['video']
        to = int(_num(op['index'], 'index', 0, len(items) - 1))
        items.insert(to, items.pop(i))
        return it['id'], f'Moved clip to position {to + 1}', {'op': 'move_clip', 'id': it['id'], 'index': to}
    if track == 'captions':
        length = it['end'] - it['start']
        it['start'] = _num(op['start'], 'start', 0, MAX_DURATION)
        it['end'] = round(it['start'] + length, 3)
        for w in it.get('words') or []:
            pass  # word timings are re-derived by the renderer when moved
        it['words'] = []
    else:
        it['start'] = _num(op['start'], 'start', 0, MAX_DURATION)
    return it['id'], f'Moved to {it["start"]:.2f}s', {'op': 'move_clip', 'id': it['id'], 'start': it['start']}


def op_split_clip(tl, op):
    i, it = _video(tl, op['id'])
    if it.get('freeze'):
        raise OpError('A freeze frame cannot be split; change its duration with freeze_frame')
    at = _num(op['at'], 'at', 0.1, item_duration(it) - 0.1)
    ramp = it.get('ramp')
    if ramp:  # speed changes linearly over the clip's timeline duration
        d = (it['out'] - it['in']) / ((ramp['from'] + ramp['to']) / 2)
        cut = round(it['in'] + ramp['from'] * at + (ramp['to'] - ramp['from']) * at * at / (2 * d), 3)
    else:
        cut = round(it['in'] + at * it.get('speed', 1.0), 3)
    second = copy.deepcopy(it)
    second['id'] = new_id('v')
    second['in'] = cut
    second['transition'] = {'type': 'cut', 'duration': 0.0}
    second['keyframes'] = {}
    # Keyframes past the cut would fail validation on the shortened first half.
    it['keyframes'] = {p: kept for p, keys in (it.get('keyframes') or {}).items()
                       if (kept := [k for k in keys if k['t'] <= at])}
    it['out'] = cut
    it['ramp'] = second['ramp'] = None
    second.pop('lead', None)      # J/L offsets belong to the original outer edges
    it.pop('tail', None)
    for part in (it, second):
        if (part.get('reframe') or {}).get('path'):
            part['reframe'] = {k: v for k, v in part['reframe'].items() if k != 'path'}
    tl['tracks']['video'].insert(i + 1, second)
    return second['id'], f'Split at {at:.2f}s', {'op': 'split_clip', 'id': it['id'], 'at': at, 'new_id': second['id']}


def op_freeze_frame(tl, op):
    """Hold one frame: split the clip there and insert a silent still, or change an existing hold."""
    i, it = _video(tl, op['id'])
    hold = _num(op.get('duration', 1.0), 'duration', 0.1, 30)
    if it.get('freeze'):
        it['freeze'] = hold
        _validate_keyframes(it.get('keyframes') or {}, hold)
        return it['id'], f'Freeze frame {hold:.2f}s', {'op': 'freeze_frame', 'id': it['id'], 'duration': hold}
    if 'at' not in op:
        raise OpError('Give "at": seconds from the clip start')
    second_id, _, clean = op_split_clip(tl, {'id': it['id'], 'at': op['at']})
    second = tl['tracks']['video'][i + 1]
    still = video_item(it['file'], second['in'], round(second['in'] + 0.1, 3), origin=op.get('_origin', 'user'))
    still.update({k: copy.deepcopy(it.get(k)) for k in ('fit', 'reframe', 'effect')}, freeze=hold, mute=True)
    tl['tracks']['video'].insert(i + 1, still)
    return still['id'], f'Freeze frame {hold:.2f}s at {clean["at"]:.2f}s', {
        'op': 'freeze_frame', 'id': it['id'], 'at': clean['at'], 'duration': hold, 'new_id': still['id'], 'split_id': second_id}


def op_set_stabilize(tl, op):
    _, it = _video(tl, op['id'])
    if it.get('freeze'):
        raise OpError('A freeze frame needs no stabilization')
    strength = _num(op.get('strength', 0.5), 'strength', 0, 1)
    if strength:
        it['stabilize'] = strength
    else:
        it.pop('stabilize', None)
    return it['id'], f'Stabilization {strength:.0%}' if strength else 'Stabilization off', {
        'op': 'set_stabilize', 'id': it['id'], 'strength': strength}


def op_set_audio_offset(tl, op):
    """J cut (lead: sound before picture) and L cut (tail: sound after picture)."""
    i, it = _video(tl, op['id'])
    items = tl['tracks']['video']
    lead, tail = (_num(op.get(k, it.get(k, 0)), k, 0, MAX_OFFSET) for k in ('lead', 'tail'))
    if lead or tail:
        meta = media_info(it['file'])
        if it.get('ramp') or it.get('freeze') or not meta.get('audio'):
            raise OpError('J/L cuts need a clip with sound and constant speed')
        speed = it.get('speed', 1.0)
        if lead and not i or tail and i == len(items) - 1:
            raise OpError('lead needs a clip before this one; tail needs a clip after it')
        if lead * speed > it['in'] + 1e-6:
            raise OpError(f'Only {it["in"] / speed:.2f} s of sound exists before this clip')
        if tail * speed > meta['duration'] - it['out'] + 1e-6:
            raise OpError(f'Only {(meta["duration"] - it["out"]) / speed:.2f} s of sound exists after this clip')
        if lead and lead > item_duration(items[i - 1]) - 0.1 or tail and tail > item_duration(items[i + 1]) - 0.1:
            raise OpError('The offset is longer than the neighbouring clip')
    for k, v in (('lead', lead), ('tail', tail)):
        if v:
            it[k] = v
        else:
            it.pop(k, None)
    return it['id'], f'Sound leads {lead:.2f}s, trails {tail:.2f}s', {'op': 'set_audio_offset', 'id': it['id'], 'lead': lead, 'tail': tail}


def _key(key):
    if not isinstance(key, dict) or not re.fullmatch(r'#[0-9a-fA-F]{6}', str(key.get('color', ''))):
        raise OpError('Key colour must look like #00FF00')
    return {'color': key['color'].upper(), 'similarity': _num(key.get('similarity', 0.12), 'similarity', 0.01, 0.5),
            'blend': _num(key.get('blend', 0.05), 'blend', 0, 0.5)}


def op_set_chroma_key(tl, op):
    track, _, it = find(tl, op['id'])
    if track != 'overlay':
        raise OpError('Chroma key applies to V2 overlays; put the green-screen clip above the background')
    if op['color'] is None:
        it.pop('key', None)
        return it['id'], 'Chroma key off', {'op': 'set_chroma_key', 'id': it['id'], 'color': None}
    it['key'] = _key({k: op[k] for k in ('color', 'similarity', 'blend') if k in op})
    return it['id'], f'Chroma key {it["key"]["color"]}', {'op': 'set_chroma_key', 'id': it['id'], **it['key']}


def op_delete_item(tl, op):
    track, i, it = find(tl, op['id'])
    tl['tracks'][track].pop(i)
    return it['id'], f'Removed {track} item', {'op': 'delete_item', 'id': it['id'], 'track': track}


def op_set_speed(tl, op):
    _, it = _video(tl, op['id'])
    if it.get('freeze'):
        raise OpError('A freeze frame has no speed; change its duration with freeze_frame')
    if 'from' not in op and 'to' not in op and 'speed' not in op and 'smooth' in op:
        op = {**op, **({'from': it['ramp']['from'], 'to': it['ramp']['to']} if it.get('ramp') else {'speed': it.get('speed', 1.0)})}
    if 'from' in op or 'to' in op:
        it['ramp'] = {'from': _num(op['from'], 'from', 0.25, 4), 'to': _num(op['to'], 'to', 0.25, 4)}
        it['speed'] = 1.0
        msg = f'Speed ramp {it["ramp"]["from"]}× → {it["ramp"]["to"]}×'
        clean = {'op': 'set_speed', 'id': it['id'], 'from': it['ramp']['from'], 'to': it['ramp']['to']}
    else:
        it['speed'] = _num(op['speed'], 'speed', 0.25, 4)
        it['ramp'] = None
        msg = f'Speed {it["speed"]}×'
        clean = {'op': 'set_speed', 'id': it['id'], 'speed': it['speed']}
    if 'smooth' in op:
        it['smooth'] = clean['smooth'] = bool(op['smooth'])
        msg += ', interpolated' if it['smooth'] else ''
    if it.get('ramp'):  # ramped sound is muted, so there is nothing to offset
        it.pop('lead', None)
        it.pop('tail', None)
    _validate_keyframes(it.get('keyframes') or {}, item_duration(it))
    return it['id'], msg, clean


def op_set_transition(tl, op):
    _, transitions, _, _ = _registry()
    _, it = _video(tl, op['id'])
    kind = _choice(op['type'], 'transition', transitions)
    d = 0.0 if kind == 'cut' else _num(op.get('duration', 0.4), 'duration', 0.1, 2)
    it['transition'] = {'type': kind, 'duration': d}
    return it['id'], f'Transition {kind}' + (f' {d:.2f}s' if d else ''), {'op': 'set_transition', 'id': it['id'], 'type': kind, 'duration': d}


def op_set_effect(tl, op):
    effects, _, _, _ = _registry()
    _, it = _video(tl, op['id'])
    it['effect'] = _choice(op['effect'], 'effect', effects)
    return it['id'], f'Effect {it["effect"]}', {'op': 'set_effect', 'id': it['id'], 'effect': it['effect']}


def op_set_keyframes(tl, op):
    track, _, it = find(tl, op['id'])
    if track not in ('video', 'overlay'):
        raise OpError('Keyframes apply to video and overlay items')
    prop = _choice(op['prop'], 'property', KEYFRAME_PROPS)
    keys = [{'t': _num(k['t'], 't', 0), 'v': _num(k['v'], 'v'), 'ease': k.get('ease', 'ease-in-out')} for k in op.get('keys') or []]
    kfs = dict(it.get('keyframes') or {})
    if keys:
        kfs[prop] = keys
    else:
        kfs.pop(prop, None)
    length = item_duration(it) if track == 'video' else it['out'] - it['in']
    _validate_keyframes(kfs, length)
    it['keyframes'] = kfs
    return it['id'], f'{len(keys)} {prop} keyframe(s)', {'op': 'set_keyframes', 'id': it['id'], 'prop': prop, 'keys': keys}


def auto_focus(name, a, b):
    """Overlap-weighted saliency centre of a source range, measured by studio.analysis (not face tracking)."""
    try:
        from . import analysis
        data = analysis.cached(name) or analysis.analyze(name)
    except Exception:
        return None
    total = wx = wy = 0.0
    for f in data.get('focus') or []:
        w = min(b, float(f['end'])) - max(a, float(f['start']))
        if w > 0:
            total += w
            wx += w * float(f['x'])
            wy += w * float(f['y'])
    if total <= 0:
        return None
    return round(min(1, max(0, wx / total)), 3), round(min(1, max(0, wy / total)), 3)


def _path(keys, length):
    """Animated crop offset: [{t, x}] with increasing clip times."""
    if not isinstance(keys, list) or not 1 <= len(keys) <= 32:
        raise OpError('A reframe path has 1-32 keys')
    out, prev = [], -1.0
    for k in keys:
        t = _num(k['t'], 'path time', 0, length + 0.01)
        if t <= prev:
            raise OpError('Path times must increase')
        prev = t
        out.append({'t': t, 'x': _num(k['x'], 'path x', 0, 1)})
    return out


def _sound(design):
    """Synthesized sound design: beat bed, hits on cuts, whooshes, a riser, cut crossfades."""
    if design is None:
        return None
    if not isinstance(design, dict):
        raise OpError('sound must be an object')
    riser = design.get('riser')
    whoosh = design.get('whoosh') or []
    if not isinstance(whoosh, list) or len(whoosh) > MAX_ITEMS['video']:
        raise OpError('Invalid whoosh list')
    return {'bpm': _num(design.get('bpm', 120), 'bpm', 40, 220), 'bed': bool(design.get('bed', True)),
            'hits': bool(design.get('hits', True)), 'level': _num(design.get('level', 1.0), 'level', 0, 1.5),
            'duck_db': _num(design.get('duck_db', 8), 'duck_db', 0, 30),
            'crossfade': _num(design.get('crossfade', 0.04), 'crossfade', 0, 0.1),
            'whoosh': [_text(i, 'whoosh id', 40) for i in whoosh],
            'riser': None if riser is None else _num(riser, 'riser', 0, MAX_DURATION)}


def op_set_reframe(tl, op):
    _, it = _video(tl, op['id'])
    mode = _choice(op.get('mode', 'manual'), 'mode', REFRAME_MODES)
    rf = {'mode': mode, 'x': _num(op.get('x', 0.5), 'x', 0, 1), 'y': _num(op.get('y', 0.5), 'y', 0, 1)}
    if mode == 'auto':
        focus = auto_focus(it['file'], it['in'], it['out'])
        if focus:
            rf['x'], rf['y'] = focus
            rf['source'] = 'saliency'
        else:
            rf['source'] = 'unavailable'
    if op.get('fit') is not None:
        it['fit'] = _choice(op['fit'], 'fit', FITS)
    if op.get('path') is not None:
        rf['path'] = _path(op['path'], item_duration(it))
    it['reframe'] = rf
    return it['id'], f'Reframe {mode} ({rf["x"]:.2f}, {rf["y"]:.2f})', {'op': 'set_reframe', 'id': it['id'], **rf, 'fit': it.get('fit')}


def op_set_audio(tl, op):
    track, _, it = find(tl, op['id'])
    if track not in ('video', 'overlay', 'audio'):
        raise OpError('Not an audio-bearing item')
    if 'volume' in op:
        it['volume'] = _num(op['volume'], 'volume', 0, 2)
    if 'mute' in op:
        it['mute'] = bool(op['mute'])
    return it['id'], f'Audio volume {it.get("volume", 1.0)}' + (' (muted)' if it.get('mute') else ''), {'op': 'set_audio', 'id': it['id'], 'volume': it.get('volume'), 'mute': it.get('mute', False)}


def op_add_text(tl, op):
    _, _, text_presets, _ = _registry()
    it = {'id': new_id('t'), 'text': _text(op['text'], 'text'), 'start': _num(op['start'], 'start', 0, MAX_DURATION),
          'duration': _num(op.get('duration', 2.5), 'duration', 0.2, 60),
          'preset': _choice(op.get('preset', 'title'), 'preset', text_presets),
          'position': _choice(op.get('position', 'top'), 'position', POSITIONS), 'origin': op.get('_origin', 'user')}
    tl['tracks']['text'].append(it)
    return it['id'], f'Text “{it["text"][:40]}”', {'op': 'add_text', **{k: it[k] for k in ('id', 'text', 'start', 'duration', 'preset', 'position')}}


def op_edit_text(tl, op):
    _, _, text_presets, _ = _registry()
    track, _, it = find(tl, op['id'])
    if track == 'text':
        if 'text' in op:
            it['text'] = _text(op['text'], 'text')
        if 'start' in op:
            it['start'] = _num(op['start'], 'start', 0, MAX_DURATION)
        if 'duration' in op:
            it['duration'] = _num(op['duration'], 'duration', 0.2, 60)
        if 'preset' in op:
            it['preset'] = _choice(op['preset'], 'preset', text_presets)
        if 'position' in op:
            it['position'] = _choice(op['position'], 'position', POSITIONS)
        clean = {'op': 'edit_text', **{k: it[k] for k in ('id', 'text', 'start', 'duration', 'preset', 'position')}}
    elif track == 'captions':
        if 'text' in op:
            new = _text(op['text'], 'caption', 200)
            if new.split() != it['text'].split():
                it['words'] = []  # word timings no longer match edited text
            it['text'] = new
        if 'start' in op:
            it['start'] = _num(op['start'], 'start', 0, MAX_DURATION)
        if 'end' in op:
            it['end'] = _num(op['end'], 'end', 0, MAX_DURATION)
        if it['end'] <= it['start']:
            raise OpError('Caption end must follow start')
        clean = {'op': 'edit_text', **{k: it[k] for k in ('id', 'text', 'start', 'end')}}
    else:
        raise OpError('Not a text or caption item')
    return it['id'], f'Edited “{it["text"][:40]}”', clean


def op_set_captions(tl, op):
    _, _, _, caption_presets = _registry()
    items = []
    for c in op.get('items') or []:
        words = [{'start': _num(w['start'], 'word start', 0), 'end': _num(w['end'], 'word end', 0), 'word': _text(w['word'], 'word', 60)}
                 for w in (c.get('words') or [])]
        items.append({'id': new_id('c'), 'start': _num(c['start'], 'start', 0, MAX_DURATION), 'end': _num(c['end'], 'end', 0, MAX_DURATION),
                      'text': _text(c['text'], 'caption', 200), 'words': words, 'origin': op.get('_origin', 'user')})
    if len(items) > MAX_ITEMS['captions']:
        raise OpError('Too many captions')
    tl['tracks']['captions'] = sorted(items, key=lambda c: c['start'])
    if op.get('style') is not None:
        tl['caption_style'] = _choice(op['style'], 'caption style', caption_presets)
    return None, f'{len(items)} caption(s) set', {'op': 'set_captions', 'count': len(items), 'style': tl.get('caption_style')}


def op_add_overlay(tl, op):
    kinds = ('video', 'image')
    meta = media_info(op['file'], kinds)
    if meta.get('image'):
        a, b = 0.0, _num(op.get('out', op.get('duration', 3)), 'duration', 0.1, 60)
    else:
        a, b = _range(op['file'], op['in'], op['out'], kinds)
    it = {'id': new_id('o'), 'file': meta['name'], 'in': a, 'out': b, 'start': _num(op['start'], 'start', 0, MAX_DURATION),
          'layout': _choice(op.get('layout', 'full'), 'layout', LAYOUTS), 'keyframes': {},
          'transition': {'type': 'fade', 'duration': 0.25}, 'volume': _num(op.get('volume', 0), 'volume', 0, 2),
          'origin': op.get('_origin', 'user')}
    tl['tracks']['overlay'].append(it)
    return it['id'], f'B-roll {it["file"]} at {it["start"]:.2f}s ({it["layout"]})', {'op': 'add_overlay', **{k: it[k] for k in ('id', 'file', 'in', 'out', 'start', 'layout')}}


def op_add_audio(tl, op):
    a, b = _range(op['file'], op['in'], op['out'], ('audio', 'video'))
    it = {'id': new_id('a'), 'file': media_path(op['file'], ('audio', 'video')).name, 'in': a, 'out': b,
          'start': _num(op.get('start', 0), 'start', 0, MAX_DURATION), 'volume': _num(op.get('volume', 0.3), 'volume', 0, 2),
          'role': _choice(op.get('role', 'music'), 'role', AUDIO_ROLES),
          'fade_in': _num(op.get('fade_in', 0.5), 'fade_in', 0, 5), 'fade_out': _num(op.get('fade_out', 1.0), 'fade_out', 0, 5),
          'origin': op.get('_origin', 'user')}
    tl['tracks']['audio'].append(it)
    return it['id'], f'Audio {it["file"]} ({it["role"]})', {'op': 'add_audio', **{k: it[k] for k in ('id', 'file', 'in', 'out', 'start', 'volume', 'role')}}


def op_set_project(tl, op):
    _, _, _, caption_presets = _registry()
    changed = {}
    if 'style' in op:
        changed['style'] = tl['style'] = _choice(op['style'], 'style', e.STYLES)
    if 'format' in op:
        changed['format'] = tl['format'] = _choice(op['format'], 'format', FORMATS)
    if 'language' in op:
        changed['language'] = tl['language'] = _choice(op['language'], 'language', ('uz', 'en', 'ru', 'auto'))
    if 'caption_style' in op:
        changed['caption_style'] = tl['caption_style'] = None if op['caption_style'] is None else _choice(op['caption_style'], 'caption style', caption_presets)
    if 'brand' in op:
        b = op['brand']
        if b is not None and not re.fullmatch(r'[a-z0-9-]{1,40}', str(b)):
            raise OpError('Invalid brand id')
        changed['brand'] = tl['brand'] = b
    if 'target_lufs' in op:
        changed['target_lufs'] = tl['audio_master']['target_lufs'] = _num(op['target_lufs'], 'target_lufs', -24, -9)
    if 'denoise' in op:
        changed['denoise'] = tl['audio_master']['denoise'] = bool(op['denoise'])
    if 'voice' in op:
        changed['voice'] = tl['audio_master']['voice'] = bool(op['voice'])
    if 'duck' in op:
        changed['duck'] = tl['audio_master']['duck'] = bool(op['duck'])
    if 'sound' in op:
        changed['sound'] = tl['audio_master']['design'] = _sound(op['sound'])
    if not changed:
        raise OpError('Nothing to change')
    return None, 'Project ' + ', '.join(f'{k}={v}' for k, v in changed.items()), {'op': 'set_project', **changed}


def op_set_meta(tl, op):
    m = tl['meta']
    limits = {'hook': 160, 'post_caption': 2200, 'cta': 160, 'cover_text': 120, 'notes': 4000}
    changed = {}
    for k, lim in limits.items():
        if k in op:
            changed[k] = m[k] = _text(op[k], k, lim, allow_empty=True)
    if 'cover_time' in op:
        changed['cover_time'] = m['cover_time'] = None if op['cover_time'] is None else _num(op['cover_time'], 'cover_time', 0, MAX_DURATION)
    if 'trend' in op:
        if op['trend'] is not None and not isinstance(op['trend'], dict):
            raise OpError('trend must be an object')
        m['trend'] = op['trend']
        changed['trend'] = 'updated'
    if not changed:
        raise OpError('Nothing to change')
    return None, 'Updated ' + ', '.join(changed), {'op': 'set_meta', **{k: (v if k != 'post_caption' else v[:80]) for k, v in changed.items()}}


def _undo(job):
    hist = e.job_dir(job) / 'history'
    versions = sorted(hist.glob('v*.json')) if hist.is_dir() else []
    if not versions:
        raise OpError('Nothing to undo')
    current = load(job)
    prev = json.loads(versions[-1].read_text(encoding='utf-8'))
    _write_atomic(hist / f'redo-{current["version"]:05}.json', current)
    versions[-1].unlink()
    prev['version'] = current['version'] + 1  # versions only move forward; content is restored
    _write_atomic(path(job), prev)
    return prev, 'Undo'


def _redo(job):
    hist = e.job_dir(job) / 'history'
    redo = sorted(hist.glob('redo-*.json')) if hist.is_dir() else []
    if not redo:
        raise OpError('Nothing to redo')
    current = load(job)
    nxt = json.loads(redo[-1].read_text(encoding='utf-8'))
    redo[-1].unlink()
    _write_atomic(hist / f'v{current["version"]:05}.json', current)
    nxt['version'] = current['version'] + 1
    _write_atomic(path(job), nxt)
    return nxt, 'Redo'


OPS = {
    'add_clip': op_add_clip, 'trim_clip': op_trim_clip, 'move_clip': op_move_clip, 'split_clip': op_split_clip,
    'delete_item': op_delete_item, 'set_speed': op_set_speed, 'set_transition': op_set_transition,
    'set_effect': op_set_effect, 'set_keyframes': op_set_keyframes, 'set_reframe': op_set_reframe,
    'set_audio': op_set_audio, 'add_text': op_add_text, 'edit_text': op_edit_text, 'set_captions': op_set_captions,
    'add_overlay': op_add_overlay, 'add_audio': op_add_audio, 'set_project': op_set_project, 'set_meta': op_set_meta,
    'freeze_frame': op_freeze_frame, 'set_stabilize': op_set_stabilize, 'set_audio_offset': op_set_audio_offset,
    'set_chroma_key': op_set_chroma_key,
    'undo': _undo, 'redo': _redo,
}
