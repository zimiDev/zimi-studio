"""Dependency-free MCP stdio server ``zimi``: the only way Claude agents touch a project.

No tool accepts a filesystem path. Every edit goes through ``timeline.apply_op`` with
``origin: claude``.

Two modes:
  job-bound   ``ZIMI_JOB`` set (headless bridge): one job, edit and read tools only.
  standalone  no ``ZIMI_JOB`` (interactive ``claude`` via .mcp.json): starts with no current
              project and adds the session tools (create/open project, render, status, outputs).

Environment (set by ``studio.claude_bridge``):
  ZIMI_JOB               12-hex job id (job-bound mode)
  ZIMI_FILES             JSON list of the video files selected for this job (restricts video access)
  ZIMI_ALLOW_TRANSCRIPT  "1" only when the operator consented to send transcript text to Claude

Attribution: MCP does not say which subagent made a call. The PreToolUse hook writes
``actors.jsonl`` (in the job folder, or ``projects/.sessions`` when standalone); a call is matched by tool-use id when the client sends one in
``params._meta``, otherwise by the oldest unused record for the same tool within 10 s.
The fallback can swap identities when two agents call the same tool at the same moment.
"""
from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import subprocess
import sys
import threading
import time

from . import engine as e
from . import frames
from . import jobs
from . import motion
from . import runner
from . import telemetry
from . import timeline
from .catalog import list_styles as catalog_styles

SERVER = {'name': 'zimi', 'version': '0.4.0'}
PROTOCOL = '2025-06-18'
ACTOR_WINDOW = 10.0
TRANSCRIBE_TIMEOUT = 120.0
JOB_RE = re.compile(r'[a-f0-9]{12}')
MAX_WAIT = 50
SESSION_TOOLS = ('list_projects', 'create_project', 'open_project', 'render', 'job_status', 'get_outputs', 'studio_url')
# Standalone tools that work while no project is open (catalogue reads and session tools).
NO_PROJECT = frozenset(SESSION_TOOLS) | {'list_media', 'list_styles', 'list_presets', 'generate_motion_scenes',
                                        'get_frames', 'get_scene_frames', 'get_footage_report', 'sync_clips'}
NO_PROJECT_MESSAGE = 'No project is open. Call create_project, or list_projects and then open_project.'
INSTRUCTIONS = ('Interactive ZIMI Studio session. Create or open a project, edit it with the tools, call render, '
                'poll job_status until it is done or failed, look at the result with get_render_frames, '
                'then report get_outputs and the QA result exactly. '
                'Offer studio_url so the user can watch. Never claim an export without job_status showing it.')


class ToolError(ValueError):
    """Message is safe to return to the model."""


# --------------------------------------------------------------------------- schemas

def _obj(props=None, required=()):
    return {'type': 'object', 'properties': props or {}, 'required': list(required), 'additionalProperties': False}


def _num(lo=None, hi=None, desc=None):
    s = {'type': 'number'}
    if lo is not None:
        s['minimum'] = lo
    if hi is not None:
        s['maximum'] = hi
    if desc:
        s['description'] = desc
    return s


def _str(desc=None, limit=None, enum=None):
    s = {'type': 'string'}
    if desc:
        s['description'] = desc
    if limit:
        s['maxLength'] = limit
    if enum is not None:
        s['enum'] = sorted(enum)
    return s


def _nullable(schema):
    s = dict(schema)
    s['type'] = [s['type'], 'null']
    if 'enum' in s:
        s['enum'] = s['enum'] + [None]
    return s


def registries():
    """Effect, transition, text preset and caption preset ids (same source as validation)."""
    return timeline._registry()


def session_specs():
    job = _str('12-character project id from list_projects', 12)
    consent = {'type': 'boolean', 'description': 'true ONLY after the user explicitly agreed to send transcript text to Claude'}
    return [
        ('list_projects', 'Existing projects, newest first.', _obj()),
        ('create_project', 'Create a new project with an empty timeline and make it current. files are bare names from '
         'list_media (add them with add_clip afterwards).',
         _obj({'files': {'type': 'array', 'items': _str(limit=128), 'maxItems': 40}, 'format': _str(enum=timeline.FORMATS),
               'style': _str(enum=list(e.STYLES) + ['auto']), 'language': _str(enum=('uz', 'en', 'ru', 'auto')),
               'transcript_consent': consent}, ('format',))),
        ('open_project', 'Make an existing project current.', _obj({'job': job, 'transcript_consent': consent}, ('job',))),
        ('render', 'Start rendering the current project in the background and return immediately. Then poll job_status.',
         _obj({'quality': _str(enum=('preview', 'full'))}, ('quality',))),
        ('job_status', 'Render status, stage, progress and QA summary. wait: seconds to wait for a running render to finish.',
         _obj({'job': job, 'wait': _num(0, MAX_WAIT)})),
        ('get_outputs', 'Files in output/ for a project, with QA pass/fail.', _obj({'job': job})),
        ('studio_url', 'Browser link to watch this project in the Studio view, and whether the UI server is running.', _obj()),
    ]


def build_tools(session=False):
    """The job-bound tool list; ``session=True`` gives the standalone (interactive) list."""
    effects, transitions, text_presets, caption_presets = registries()
    item = _str('Timeline item id from get_project, e.g. v_1a2b3c', 8)
    file = _str('Media file name from list_media (never a path)', 128)
    t_in = _num(0, desc='Source in point, seconds')
    t_out = _num(0, desc='Source out point, seconds')
    start = _num(0, timeline.MAX_DURATION, 'Absolute timeline start, seconds')
    style = _str(enum=e.STYLES)
    language = _str(enum=('uz', 'en', 'ru', 'auto'))
    fmt = _str(enum=timeline.FORMATS)
    word = _obj({'start': _num(0), 'end': _num(0), 'word': _str(limit=60)}, ('start', 'end', 'word'))
    caption = _obj({'start': start, 'end': _num(0, timeline.MAX_DURATION), 'text': _str(limit=200),
                    'words': {'type': 'array', 'items': word, 'maxItems': 80}}, ('start', 'end', 'text'))
    key = _obj({'t': _num(0, desc='Seconds from clip start'), 'v': _num(), 'ease': _str(enum=timeline.EASINGS)}, ('t', 'v'))
    trend = _obj({'report_id': _str(limit=64), 'note': _str(limit=400), 'confidence': _str(limit=20)})

    specs = [
        # read
        ('get_project', 'Summary of this job: clips with absolute start/end and ids, text, captions, audio, meta, duration.', _obj()),
        ('get_timeline', 'Full timeline JSON.', _obj()),
        ('list_media', 'Media available to this job with duration, size and audio presence.', _obj()),
        ('get_analysis', 'Measured analysis of one source: silences, scenes, loudness, motion, focus.', _obj({'file': file}, ('file',))),
        ('get_footage_report', 'Measured problems in the footage: blurry, under- and overexposed spans of each video, and '
         'footage repeated between files. Default: all videos of this job.',
         _obj({'files': {'type': 'array', 'items': file, 'maxItems': 40}})),
        ('sync_clips', 'Multicamera: measure the offset between two recordings of the same event from their sound. '
         'Then cut between them with add_clip using in + offset.', _obj({'a': file, 'b': file}, ('a', 'b'))),
        ('get_frames', 'SEE the footage: a contact sheet (image) of evenly spaced frames from one source video, each '
         'stamped with its source time. Look before choosing shots; write on-screen text only about what is visible.',
         _obj({'file': file, 'start': _num(0, desc='Source seconds, default 0'), 'end': _num(0, desc='Source seconds, default end'),
               'count': _num(1, frames.MAX_COUNT), 'width': _num(frames.MIN_WIDTH, frames.MAX_WIDTH, 'Width of each frame')},
              ('file',))),
        ('get_scene_frames', 'SEE the footage: one thumbnail per detected scene (sampled evenly when there are more than '
         f'{frames.MAX_SCENES}), with each scene\'s source times.', _obj({'file': file}, ('file',))),
        ('get_render_frames', 'SEE your own result: a contact sheet (image) of the latest rendered output of this project, '
         'each cell stamped with its output time, plus that render\'s QA summary and whether the timeline changed since. '
         'Default: 12 frames of the newest render. Use start/end (output seconds, e.g. 0 to 1.5) to inspect a moment.',
         _obj({'which': _str(enum=('preview', 'full')), 'count': _num(1, frames.MAX_COUNT),
               'width': _num(frames.MIN_WIDTH, frames.MAX_WIDTH, 'Width of each frame'),
               'start': _num(0, desc='Output seconds, default 0'), 'end': _num(0, desc='Output seconds, default end')})),
        ('get_transcript', 'Local transcript of one source (source-time seconds). Only with operator consent.',
         _obj({'file': file, 'words': {'type': 'boolean', 'description': 'Include word timings'}}, ('file',))),
        ('list_styles', 'All style ids; pass id for that style\'s full render parameters.', _obj({'id': style})),
        ('list_presets', 'Valid effect, transition, text preset and caption preset ids.', _obj()),
        ('get_trend_report', 'Stored trend evidence report.', _obj({'id': _str(limit=64)}, ('id',))),
        # edit
        ('create_timeline', 'Create an empty timeline if the job has none.', _obj({'format': fmt, 'style': style, 'language': language})),
        ('add_clip', 'Add a source range to V1 (magnetic track).',
         _obj({'file': file, 'in': t_in, 'out': t_out, 'index': _num(0)}, ('file', 'in', 'out'))),
        ('trim_clip', 'Change the source range of a media item.', _obj({'id': item, 'in': t_in, 'out': t_out}, ('id',))),
        ('move_clip', 'V1: move to position "index". Other tracks: set absolute "start".',
         _obj({'id': item, 'index': _num(0), 'start': start}, ('id',))),
        ('split_clip', 'Split a V1 clip "at" seconds from its own start.', _obj({'id': item, 'at': _num(0.1)}, ('id', 'at'))),
        ('delete_item', 'Delete any timeline item.', _obj({'id': item}, ('id',))),
        ('set_speed', 'Constant "speed", or a ramp with both "from" and "to" (0.25-4).',
         _obj({'id': item, 'speed': _num(0.25, 4), 'from': _num(0.25, 4), 'to': _num(0.25, 4),
               'smooth': {'type': 'boolean', 'description': 'Below 1x: compute in-between frames (slow to render; '
                          'can smear fast or crossing motion, so check the frames)'}}, ('id',))),
        ('freeze_frame', 'Hold the frame "at" seconds from the clip start for "duration" seconds (splits the clip and '
         'inserts a silent still). On an existing freeze frame, only changes its duration.',
         _obj({'id': item, 'at': _num(0.1), 'duration': _num(0.1, 30)}, ('id', 'duration'))),
        ('set_stabilize', 'Steady a shaky V1 clip: strength 0 (off) to 1. Crops in slightly. Not for deliberate camera moves.',
         _obj({'id': item, 'strength': _num(0, 1)}, ('id', 'strength'))),
        ('set_audio_offset', 'J cut: "lead" seconds of this clip\'s sound before its picture. L cut: "tail" seconds of its '
         'sound over the next picture. The neighbour\'s sound gives way. 0 removes.',
         _obj({'id': item, 'lead': _num(0, timeline.MAX_OFFSET), 'tail': _num(0, timeline.MAX_OFFSET)}, ('id',))),
        ('set_chroma_key', 'Make one colour of a V2 overlay transparent (green screen). color null removes the key.',
         _obj({'id': item, 'color': _nullable(_str('#RRGGBB of the screen as filmed, e.g. #00B140', 7)),
               'similarity': _num(0.01, 0.5), 'blend': _num(0, 0.5)}, ('id', 'color'))),
        ('set_transition', 'Transition into a V1 clip. Changes later clip timings.',
         _obj({'id': item, 'type': _str(enum=transitions), 'duration': _num(0.1, 2)}, ('id', 'type'))),
        ('set_effect', 'Visual effect on a V1 clip.', _obj({'id': item, 'effect': _str(enum=effects)}, ('id', 'effect'))),
        ('set_keyframes', 'Replace keyframes of one property (empty list removes).',
         _obj({'id': item, 'prop': _str(enum=timeline.KEYFRAME_PROPS), 'keys': {'type': 'array', 'items': key, 'maxItems': 32}},
              ('id', 'prop', 'keys'))),
        ('set_reframe', 'Crop centre of a V1 clip (x, y in 0..1) and fill/fit. track:true makes a full-bleed crop that '
         'follows the subject through the shot (falls back to fit when it cannot follow). Check the result with '
         'get_render_frames.',
         _obj({'id': item, 'mode': _str(enum=timeline.REFRAME_MODES), 'x': _num(0, 1), 'y': _num(0, 1),
               'fit': _str(enum=timeline.FITS), 'track': {'type': 'boolean'}}, ('id',))),
        ('set_audio', 'Volume (0-2) or mute of a media item.', _obj({'id': item, 'volume': _num(0, 2), 'mute': {'type': 'boolean'}}, ('id',))),
        ('add_text', 'Add an on-screen title or callout.',
         _obj({'text': _str(limit=timeline.TEXT_LIMIT), 'start': start, 'duration': _num(0.2, 60),
               'preset': _str(enum=text_presets), 'position': _str(enum=timeline.POSITIONS)}, ('text', 'start'))),
        ('edit_text', 'Edit a text item or one caption.',
         _obj({'id': item, 'text': _str(limit=200), 'start': start, 'duration': _num(0.2, 60), 'end': _num(0, timeline.MAX_DURATION),
               'preset': _str(enum=text_presets), 'position': _str(enum=timeline.POSITIONS)}, ('id',))),
        ('set_captions', 'Replace the whole caption track (absolute timeline times, no overlaps).',
         _obj({'items': {'type': 'array', 'items': caption, 'maxItems': timeline.MAX_ITEMS['captions']},
               'style': _str(enum=caption_presets)}, ('items',))),
        ('add_overlay', 'B-roll or picture-in-picture on V2. Video needs in/out; an image needs duration.',
         _obj({'file': file, 'in': t_in, 'out': t_out, 'duration': _num(0.1, 60), 'start': start,
               'layout': _str(enum=timeline.LAYOUTS), 'volume': _num(0, 2)}, ('file', 'start'))),
        ('add_audio', 'Operator-supplied music, voice-over or effect on A2.',
         _obj({'file': file, 'in': t_in, 'out': t_out, 'start': start, 'volume': _num(0, 2),
               'role': _str(enum=timeline.AUDIO_ROLES), 'fade_in': _num(0, 5), 'fade_out': _num(0, 5)}, ('file', 'in', 'out'))),
        ('set_project', 'Project style, format, language, caption style, brand kit, audio mastering.',
         _obj({'style': style, 'format': fmt, 'language': language, 'caption_style': _nullable(_str(enum=caption_presets)),
               'brand': _nullable(_str(limit=40)), 'target_lufs': _num(-24, -9), 'denoise': {'type': 'boolean'},
               'duck': {'type': 'boolean'},
               'voice': {'type': 'boolean', 'description': 'Voice enhancement: noise, rumble, clarity, sibilance, even level'},
               'sound': _nullable({'type': 'object', 'additionalProperties': False,
                                   'description': 'Synthesized sound design: beat bed, hits on every cut, whooshes into '
                                                  'the listed clip ids, a riser at "riser" seconds. null removes it.',
                                   'properties': {'bpm': _num(40, 220), 'bed': {'type': 'boolean'},
                                                  'hits': {'type': 'boolean'}, 'level': _num(0, 1.5),
                                                  'duck_db': _num(0, 30), 'crossfade': _num(0, 0.1),
                                                  'whoosh': {'type': 'array', 'items': _str(limit=40), 'maxItems': 60},
                                                  'riser': _nullable(_num(0, timeline.MAX_DURATION))}})})),
        ('set_meta', 'Hook, post caption, CTA, cover text/time, notes, trend reference. Never publishes anything.',
         _obj({'hook': _str(limit=160), 'post_caption': _str(limit=2200), 'cta': _str(limit=160), 'cover_text': _str(limit=120),
               'notes': _str(limit=4000), 'cover_time': _nullable(_num(0, timeline.MAX_DURATION)), 'trend': _nullable(trend)})),
        ('generate_motion_scenes', 'Build a poster-style kinetic-type video from text alone (no footage): renders the '
         'scenes and puts them on an empty V1. Use only the operator\'s wording. Give lines or brief.',
         _obj({'lines': {'type': 'array', 'items': _str(limit=motion.MAX_LINE), 'maxItems': motion.MAX_LINES},
               'brief': _str(limit=2000), 'cta': _str(limit=motion.MAX_CTA), 'language': _str(enum=motion.LANGUAGES),
               'format': fmt,
               'palette': {'type': ['string', 'object'], 'description': 'red, mono, cream, or {bg,ink,accent} as #RRGGBB',
                           'properties': {k: _str(limit=7) for k in ('bg', 'ink', 'accent')}},
               'beat': _num(motion.BEAT_MIN, motion.BEAT_MAX, 'Seconds per scene'),
               'images': {'type': 'array', 'items': _str(limit=128), 'maxItems': motion.MAX_IMAGES},
               'music': _nullable(_str('Audio file name from list_media', 128)),
               'sound': _str('Original synthesized effects (default), effects plus a beat, or none', enum=motion.SOUNDS)})),
        ('undo', 'Undo the last edit of ANY actor. Avoid while other agents are editing.', _obj()),
        ('redo', 'Redo the last undone edit.', _obj()),
        ('request_preview_render', 'Ask the worker for a preview render. Does not render now.', _obj()),
    ]
    if session:
        specs = session_specs() + [(n, d + ' Creates a project first if none is open.' if n == 'generate_motion_scenes' else d, s)
                                   for n, d, s in specs if n != 'request_preview_render']
    return [{'name': n, 'description': d, 'inputSchema': s} for n, d, s in specs]


def check(value, schema, where='arguments'):
    """Validate the JSON Schema subset used above."""
    types = schema.get('type')
    types = types if isinstance(types, list) else [types]
    kinds = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'number': (int, float), 'null': type(None)}
    if not any(isinstance(value, kinds[t]) and not (t == 'number' and isinstance(value, bool)) for t in types):
        raise ToolError(f'{where} must be {" or ".join(types)}')
    if value is None:
        return
    if 'enum' in schema and value not in schema['enum']:
        raise ToolError(f'{where} must be one of: {", ".join(str(x) for x in schema["enum"])}')
    if isinstance(value, str) and len(value) > schema.get('maxLength', 10 ** 6):
        raise ToolError(f'{where} is too long')
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not schema.get('minimum', value) <= value <= schema.get('maximum', value):
            raise ToolError(f'{where} is out of range')
    if isinstance(value, list):
        if len(value) > schema.get('maxItems', len(value)):
            raise ToolError(f'{where} has too many items')
        for i, v in enumerate(value):
            check(v, schema['items'], f'{where}[{i}]')
    if isinstance(value, dict):
        props = schema.get('properties', {})
        extra = sorted(set(value) - set(props))
        if extra:
            raise ToolError(f'{where}: unknown field(s) {", ".join(extra)[:120]}')
        missing = [k for k in schema.get('required', ()) if k not in value]
        if missing:
            raise ToolError(f'{where}: missing {", ".join(missing)}')
        for k, v in value.items():
            check(v, props[k], f'{where}.{k}')


def cached_transcript(analysis, name):
    """Newest transcript already cached by ``analysis.transcribe`` (any model/language), or None."""
    try:
        files = sorted(e.CACHE.glob(analysis.media_key(name) + '.*.transcript.json'), key=lambda p: p.stat().st_mtime)
        return json.loads(files[-1].read_text(encoding='utf-8')) if files else None
    except (AttributeError, OSError, ValueError):
        return None


# --------------------------------------------------------------------------- server

class Server:
    def __init__(self, job=None, env=None):
        env = os.environ if env is None else env
        self.standalone = job is None or job == ''
        if not self.standalone and (not isinstance(job, str) or not JOB_RE.fullmatch(job)):
            raise ValueError('ZIMI_JOB must be a 12-character hex job id')
        self.job = None if self.standalone else job
        self.files = None
        if env.get('ZIMI_FILES'):
            self.files = {str(x) for x in json.loads(env['ZIMI_FILES'])}
        self.env_transcripts = self.transcripts = env.get('ZIMI_ALLOW_TRANSCRIPT') == '1'
        self.consumed = set()
        self.session = ''  # Claude session id, learnt from the hook records (standalone only)
        self.bound = None
        self.tools = build_tools(self.standalone)
        self.schemas = {t['name']: t['inputSchema'] for t in self.tools}

    # -- attribution
    def _records(self):
        if self.standalone:
            folder = telemetry.session_dir(e.PROJECTS)
        else:
            folder = e.job_dir(self.job)
        if folder is None:
            return []
        try:
            fd = os.open(folder / 'actors.jsonl', os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return []
        with os.fdopen(fd, encoding='utf-8', errors='replace') as f:
            rows = []
            for line in f:
                with contextlib.suppress(json.JSONDecodeError):
                    r = json.loads(line)
                    if isinstance(r, dict):
                        rows.append(((r.get('tool_use_id'), r.get('t')), r))
            return rows

    def attribute(self, tool, meta):
        """Return (actor, attribution) with attribution 'meta', 'hook' or 'unverified'."""
        tool_use_id = None
        if isinstance(meta, dict):
            tool_use_id = next((v for k, v in meta.items() if 'tooluseid' in k.lower() and isinstance(v, str)), None)
        now = time.time()
        found, how = None, 'unverified'
        for key, r in self._records():
            if key in self.consumed or r.get('tool') != tool:
                continue
            if tool_use_id:
                if r.get('tool_use_id') == tool_use_id:
                    found, how = (key, r), 'meta'
                    break
            elif 0 <= now - float(r.get('t', 0)) <= ACTOR_WINDOW:
                # Another Claude session in the same folder must not lend its identity.
                if self.session and r.get('session_id') != self.session:
                    continue
                found, how = (key, r), 'hook'
                break
        if not found:
            return {'origin': 'claude', 'agent': 'director', 'agent_id': 'main'}, how
        self.consumed.add(found[0])
        r = found[1]
        if self.standalone and telemetry.session_id(r.get('session_id')):
            self.session = r['session_id']
        return {'origin': 'claude', 'agent': r.get('agent_type') or 'director', 'agent_id': r.get('agent_id') or 'main'}, how

    def _bind(self):
        """Tell the hooks which job this Claude session is working on."""
        if self.standalone and self.session and self.job and self.bound != (self.session, self.job):
            with contextlib.suppress(OSError):
                telemetry.bind(self.session, self.job, e.PROJECTS)
                self.bound = (self.session, self.job)

    def _set_job(self, job, consent=False, actor=None):
        self.job = job
        record = e.job_dir(job) / 'consent.json'
        if consent:
            record.write_text(json.dumps({'transcript': True, 'time': time.time()}), encoding='utf-8')
            e.append_event(job, {'time': time.time(), 'origin': 'system', 'agent': (actor or {}).get('agent', 'director'),
                                 'agent_id': 'system', 'action': 'transcript.consent',
                                 'message': 'Claude reported that the user agreed to send transcript text'})
        try:
            stored = json.loads(record.read_text(encoding='utf-8')).get('transcript') is True
        except (OSError, ValueError, AttributeError):
            stored = False
        self.transcripts = self.env_transcripts or stored
        self._bind()

    def _known_job(self, job):
        job = job or self.job
        if not job:
            raise ToolError(NO_PROJECT_MESSAGE)
        if not JOB_RE.fullmatch(job) or not (e.PROJECTS / job).is_dir():
            raise ToolError('No such project; use list_projects')
        return job

    # -- session tools (standalone only)
    def t_list_projects(self, args):
        return runner.projects()[:30]

    def t_create_project(self, args, actor):
        files = [self._file(f) for f in args.get('files') or []]
        fmt = args['format']
        style = args.get('style', 'auto')
        style = 'talking-head' if style == 'auto' else style
        language = args.get('language', 'uz')
        job = jobs.create({'mode': 'render', 'files': files, 'format': fmt, 'style': style, 'language': language,
                           'quality': 'preview'})
        self._set_job(job, args.get('transcript_consent') is True, actor)
        timeline.create(job, timeline.empty(job, fmt, style, language), actor)
        return {**self._project(), 'files': files}

    def t_open_project(self, args, actor):
        job = self._known_job(args['job'])
        if not timeline.path(job).is_file():
            raise ToolError('That project has no timeline')
        self._set_job(job, args.get('transcript_consent') is True, actor)
        return self._project()

    def t_render(self, args, actor):
        job = self._known_job(None)
        runner.start(job, args['quality'])
        return {'job': job, 'status': 'queued', 'quality': args['quality'],
                'next': 'Poll job_status (use wait) until status is done or failed.'}

    def t_job_status(self, args):
        job = self._known_job(args.get('job'))
        deadline = time.monotonic() + args.get('wait', 0)
        report = runner.report(job)
        while report['status'] in ('queued', 'running') and time.monotonic() < deadline:
            time.sleep(0.5)
            report = runner.report(job)
        return report

    def t_get_outputs(self, args):
        job = self._known_job(args.get('job'))
        report = runner.report(job)
        return {'job': job, 'status': report['status'], 'files': runner.outputs(job), 'qa': report.get('qa')}

    def t_studio_url(self, args):
        return runner.studio_url(self.job)

    @contextlib.contextmanager
    def _tagged(self, attribution):
        """timeline.apply_op writes its own event; add the attribution field on the way out."""
        original = e.append_event

        def tagged(job, record):
            record['attribution'] = attribution
            return original(job, record)

        e.append_event = tagged
        try:
            yield
        finally:
            e.append_event = original

    # -- helpers
    def _file(self, name, kinds=('video', 'audio', 'image')):
        try:
            p = timeline.media_path(name, kinds)
        except timeline.OpError:
            raise
        except ValueError:  # engine.safe_name: separators, traversal, odd characters
            raise ToolError('Unsafe file name; use a bare name from list_media') from None
        if (self.files is not None and p.suffix.lower() in e.VIDEO_EXT and p.name not in self.files
                and not p.name.startswith(f'motion-{self.job}-')):  # scenes generated for this job
            raise ToolError(f'{p.name} was not selected for this job')
        return p.name

    def _project(self):
        tl = timeline.load(self.job)
        layout = timeline.video_layout(tl)
        clips = [{**{k: it.get(k) for k in ('id', 'file', 'in', 'out', 'speed', 'ramp', 'fit', 'reframe', 'effect',
                                           'transition', 'volume', 'mute', 'keyframes')},
                  **{k: it[k] for k in ('smooth', 'stabilize', 'freeze', 'lead', 'tail') if it.get(k)},
                  'start': a, 'end': b} for it, (a, b) in zip(tl['tracks']['video'], layout)]
        return {'job': self.job, 'version': tl['version'], 'format': tl['format'], 'style': tl['style'],
                'language': tl['language'], 'brand': tl.get('brand'), 'caption_style': tl.get('caption_style'),
                'audio_master': tl.get('audio_master'), 'duration': timeline.duration(tl), 'video': clips,
                'overlay': tl['tracks']['overlay'], 'text': tl['tracks']['text'],
                'captions': self._redact(tl['tracks']['captions']), 'audio': tl['tracks']['audio'], 'meta': tl['meta'],
                'selected_files': sorted(self.files) if self.files is not None else None,
                'transcript_allowed': self.transcripts}

    def _redact(self, captions):
        if self.transcripts:
            return captions
        return [{'id': c['id'], 'start': c['start'], 'end': c['end'], 'text': '[withheld: no transcript consent]'} for c in captions]

    # -- read tools
    def t_get_project(self, args):
        return self._project()

    def t_get_timeline(self, args):
        tl = timeline.load(self.job)
        tl['tracks']['captions'] = self._redact(tl['tracks']['captions'])
        return tl

    def t_list_media(self, args):
        out = []
        if not e.INPUT.is_dir():
            return out
        for p in sorted(e.INPUT.iterdir()):
            if (self.standalone and re.match(r'motion-[a-f0-9]{12}-', p.name)
                    and not p.name.startswith(f'motion-{self.job}-')):  # other projects' generated scenes
                continue
            try:
                name = self._file(p.name)
                out.append(timeline.media_info(name, ('video', 'audio', 'image')))
            except Exception:  # unsupported, unselected, or unreadable files are simply not offered
                continue
        return out

    def t_get_analysis(self, args):
        name = self._file(args['file'], ('video', 'audio'))
        try:
            from . import analysis
        except ImportError:
            raise ToolError('Analysis module is not available in this installation') from None
        result = dict(analysis.analyze(name))
        for k, v in list(result.items()):
            if isinstance(v, list) and len(v) > 240:
                step = -(-len(v) // 240)
                result[k] = v[::step]
                result[k + '_sample_step'] = step
        return result

    def t_get_footage_report(self, args):
        from . import quality
        names = [self._file(n, ('video',)) for n in args['files']] if args.get('files') else [
            m['name'] for m in self.t_list_media({}) if m.get('width') and not m['name'].startswith('motion-')]
        if not names:
            raise ToolError('No video to measure')
        return quality.report(list(dict.fromkeys(names))[:40])

    def t_sync_clips(self, args):
        from . import quality
        names = [self._file(args[k], ('video',)) for k in ('a', 'b')]
        if names[0] == names[1]:
            raise ToolError('Give two different files')
        try:
            return quality.sync(*names)
        except quality.SyncError as ex:
            raise ToolError(str(ex)) from None

    def _picture(self, fn, args):
        name = self._file(args['file'], ('video',))
        try:
            sheet = fn(name, **{k: v for k, v in args.items() if k != 'file'})
        except RuntimeError:
            raise ToolError('Could not extract frames from that file') from None
        return self._image(sheet, {'file': name, **{k: sheet[k] for k in ('scenes', 'total_scenes') if k in sheet}})

    def _image(self, sheet, info):
        info = {**info, 'columns': sheet['columns'], 'order': 'left to right, top to bottom', 'times': sheet['times']}
        data = base64.b64encode(sheet['path'].read_bytes()).decode('ascii')
        return {'_content': [{'type': 'image', 'data': data, 'mimeType': 'image/jpeg'},
                             {'type': 'text', 'text': json.dumps(info, separators=(',', ':'))}]}

    def _renders(self):
        """{'preview'|'full': path} of this job's rendered files. Names come from the job id only."""
        names = {'preview': f'{self.job}.preview.mp4', 'full': f'{self.job}.mp4'}
        return {k: e.OUTPUT / n for k, n in names.items() if (e.OUTPUT / n).is_file() and not (e.OUTPUT / n).is_symlink()}

    def _render_qa(self, name):
        """QA summary of the render called ``name``, or None when the stored report is for another file."""
        try:
            data = json.loads((e.OUTPUT / f'{self.job}.qa.json').read_text(encoding='utf-8'))
            if data['file'] != name:
                return None
            checks = data['checks']
            return {**{k: data.get(k) for k in ('pass', 'duration', 'lufs', 'true_peak')},
                    'failed': [k for k, c in checks.items() if not c.get('pass') and not c.get('warning')],
                    'warnings': [k for k, c in checks.items() if not c.get('pass') and c.get('warning')]}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def t_get_render_frames(self, args):
        # Captions are burned into the picture, so frames would send transcript text to Claude.
        if not self.transcripts and (timeline.load(self.job)['tracks']['captions']
                                     or (e.OUTPUT / f'{self.job}.srt').is_file()):
            raise ToolError('The render contains captions and the operator did not consent to sending transcript text')
        renders = self._renders()
        which = args.get('which') or max(renders, key=lambda k: renders[k].stat().st_mtime, default=None)
        if which not in renders:
            raise ToolError(f'No rendered {args.get("which") or "output"} for this project yet. Render first, or report '
                            'that the picture was not reviewed.')
        path = renders[which]
        try:
            sheet = frames.render_frames(path, **{k: v for k, v in args.items() if k != 'which'})
        except (RuntimeError, OSError, KeyError, StopIteration, subprocess.SubprocessError):
            raise ToolError('Could not extract frames from the render') from None
        stale = timeline.path(self.job).stat().st_mtime > path.stat().st_mtime
        return self._image(sheet, {'render': which, 'duration': sheet['duration'],
                                   'timeline_changed_since_render': stale, 'qa': self._render_qa(path.name)})

    def t_get_frames(self, args):
        return self._picture(frames.frames, args)

    def t_get_scene_frames(self, args):
        return self._picture(frames.scene_frames, args)

    def t_get_transcript(self, args):
        if not self.transcripts:
            raise ToolError('The operator did not consent to sending transcript text. Do not guess speech content.')
        name = self._file(args['file'], ('video', 'audio'))
        try:
            from . import analysis
        except ImportError:
            raise ToolError('Analysis module is not available in this installation') from None
        box = {}
        result = cached_transcript(analysis, name)
        if result is None:
            if not analysis.whisper_available():
                raise ToolError('No cached transcript and local transcription is not installed. Do not guess speech content.')

            def work():
                try:
                    box['result'] = analysis.transcribe(name)
                except Exception as ex:
                    box['error'] = type(ex).__name__

            thread = threading.Thread(target=work, daemon=True)
            thread.start()
            thread.join(TRANSCRIBE_TIMEOUT)
            if 'error' in box:
                raise ToolError(f'Local transcription failed ({box["error"]})')
            if 'result' not in box:
                raise ToolError('Transcription is still running; retry later or continue without it')
            result = box['result']
        segments = []
        for s in result.get('segments', [])[:600]:
            row = {'start': s['start'], 'end': s['end'], 'text': s['text']}
            if args.get('words'):
                row['words'] = [{'start': w['start'], 'end': w['end'], 'word': w['word']} for w in s.get('words') or []]
            segments.append(row)
        return {'file': name, 'language': result.get('language'), 'segments': segments}

    def t_list_styles(self, args):
        styles = catalog_styles()
        try:
            from .presets import STYLE_PRESETS
        except ImportError:
            STYLE_PRESETS = {}
        if 'id' not in args:
            return [{k: s[k] for k in ('id', 'name', 'family', 'pace')} for s in styles]
        base = next(s for s in styles if s['id'] == args['id'])
        return {**base, 'render': STYLE_PRESETS.get(args['id'])}

    def t_list_presets(self, args):
        effects, transitions, text_presets, caption_presets = registries()
        return {'effects': sorted(effects), 'transitions': sorted(transitions),
                'text_presets': sorted(text_presets), 'caption_presets': sorted(caption_presets)}

    def t_get_trend_report(self, args):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', args['id']):
            raise ToolError('Invalid report id')
        try:
            from . import trends
        except ImportError:
            raise ToolError('Trend module is not available in this installation') from None
        report = trends.get_report(args['id'])
        if not report:
            raise ToolError('No such trend report')
        return report

    # -- edit tools
    def t_create_timeline(self, args, actor):
        if timeline.path(self.job).is_file():
            raise ToolError('A timeline already exists; use set_project to change it')
        tl = timeline.empty(self.job, args.get('format', '9:16'), args.get('style', 'talking-head'), args.get('language', 'uz'))
        timeline.create(self.job, tl, actor)
        return self._project()

    def t_request_preview_render(self, args, actor):
        data = json.dumps({'time': time.time(), 'quality': 'preview', 'agent': actor['agent'], 'agent_id': actor['agent_id']})
        fd = os.open(e.job_dir(self.job) / 'render-request.json', os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(data)
        return 'queued; worker renders after agents finish'

    def t_generate_motion_scenes(self, args, actor):
        if self.job is None:
            spec = motion.validate_spec(args)  # no empty project for a rejected request
            job = jobs.create({'mode': 'render', 'files': [], 'format': spec['format'], 'style': motion.STYLE,
                               'language': spec['language'], 'quality': 'preview'})
            self._set_job(job, actor=actor)
        return motion.build(self.job, args, actor)

    def _tracked_crop(self, item_id):
        """Reframe args for a full-bleed crop that follows the subject (same planner as the story assembler)."""
        from . import reframe
        tl = timeline.load(self.job)
        it = next((v for v in tl['tracks']['video'] if v['id'] == item_id), None)
        if it is None:
            raise ToolError('No V1 clip with that id')
        info = timeline.media_info(it['file'])
        if info.get('image'):
            raise ToolError('track works on video clips only')
        w, h = timeline.FORMATS[tl['format']]
        fraction = (w / h) / (info['width'] / info['height'])
        if fraction >= 1:
            return {'fit': 'fill'}
        keys, _ = reframe.crop_path(reframe.track(it['file']), it['in'], it['out'], fraction)
        if keys is None:
            return {'fit': 'fit'}
        out = {'x': round(sorted(k['x'] for k in keys)[len(keys) // 2], 4), 'y': 0.5, 'fit': 'fill'}
        if len(keys) > 1:
            out['path'] = keys
        return out

    def _op(self, name, args, actor):
        args = dict(args)
        kinds = {'add_clip': ('video',), 'add_overlay': ('video', 'image'), 'add_audio': ('video', 'audio')}
        if name in kinds:
            args['file'] = self._file(args['file'], kinds[name])
        if name == 'set_captions' and not self.transcripts:
            raise ToolError('Captions require transcript consent; do not invent speech')
        if name == 'set_reframe' and args.pop('track', False):
            args.update(self._tracked_crop(args['id']))
        op = {**args, 'op': name}
        if name.startswith('add_') or name == 'set_captions':
            op['_origin'] = 'claude'
        tl, event = timeline.apply_op(self.job, op, actor)
        clean = event['op']
        return {'ok': True, 'version': tl['version'], 'target': event['target'], 'message': event['message'],
                'applied': clean, 'duration': timeline.duration(tl)}

    def call(self, name, args, meta=None):
        """Run one tool and return an MCP tool result. Never raises."""
        try:
            if self.standalone and name == 'request_preview_render':
                raise ToolError('In this session use render {"quality":"preview"} and then job_status')
            if name not in self.schemas:
                raise ToolError('Unknown tool')
            args = {} if args is None else args
            is_edit = name in timeline.OPS or name in ('create_timeline', 'generate_motion_scenes', 'request_preview_render',
                                                       'create_project', 'open_project', 'render')
            # Consume the hook record even when the call is rejected, so it cannot be reused.
            actor, how = self.attribute(name, meta)
            self._bind()
            check(args, self.schemas[name])
            if self.job is None and name not in NO_PROJECT:
                raise ToolError(NO_PROJECT_MESSAGE)
            if not is_edit:
                result = getattr(self, 't_' + name)(args)
            else:
                with self._tagged(how):
                    result = self._op(name, args, actor) if name in timeline.OPS else getattr(self, 't_' + name)(args, actor)
            if isinstance(result, dict) and '_content' in result:
                return {'content': result['_content'], 'isError': False}
            text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, separators=(',', ':'))
            return {'content': [{'type': 'text', 'text': text}], 'isError': False}
        except (ToolError, timeline.OpError, runner.RunnerError) as ex:
            message = str(ex)
        except KeyError as ex:
            message = f'Missing argument: {ex.args[0]}'
        except ValueError as ex:
            # Spec and media validation messages are written for the model; anything with a path is not repeated.
            message = str(ex) if self.standalone and '/' not in str(ex) else f'{name} failed (ValueError)'
        except Exception as ex:  # exception text may contain local paths
            print(f'zimi mcp: {name}: {ex!r}', file=sys.stderr)
            message = f'{name} failed ({type(ex).__name__})'
        return {'content': [{'type': 'text', 'text': message}], 'isError': True}

    # -- protocol
    def handle(self, msg):
        """One JSON-RPC message -> response dict, or None for notifications."""
        if not isinstance(msg, dict) or not isinstance(msg.get('method'), str):
            return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid request'}}
        if 'id' not in msg:
            return None
        method, params = msg['method'], msg.get('params') or {}
        reply = {'jsonrpc': '2.0', 'id': msg['id']}
        if method == 'initialize':
            version = params.get('protocolVersion')
            reply['result'] = {'protocolVersion': version if isinstance(version, str) else PROTOCOL,
                               'capabilities': {'tools': {}}, 'serverInfo': SERVER}
            if self.standalone:
                reply['result']['instructions'] = INSTRUCTIONS
        elif method == 'ping':
            reply['result'] = {}
        elif method == 'tools/list':
            reply['result'] = {'tools': self.tools}
        elif method == 'tools/call':
            reply['result'] = self.call(params.get('name'), params.get('arguments'), params.get('_meta'))
        else:
            reply['error'] = {'code': -32601, 'message': 'Method not found'}
        return reply


def serve(stdin, stdout, job=None, env=None):
    env = os.environ if env is None else env
    server = Server(job or env.get('ZIMI_JOB') or None, env)
    for line in stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            reply = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}
        else:
            reply = server.handle(msg)
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=False, separators=(',', ':')) + '\n')
            stdout.flush()


def main():
    out = sys.stdout
    sys.stdout = sys.stderr  # stray library prints must not corrupt the protocol
    try:
        serve(sys.stdin, out)
    except ValueError as ex:
        print(f'zimi mcp: {ex}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
