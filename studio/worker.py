"""One production job: ``python -m studio.worker <job> [--resume]``.

request.json: {mode: auto|claude|render|plan, files, brief, style, format, duration, language,
quality, encoder, transcribe, allow_model_download, consent, trend_ids, pace, plan, motion}

Stages: analyze -> plan -> edit -> render -> qa -> package. ``--resume`` skips stages already done.
A failure is recorded as ``job.failed``; nothing is reported complete unless the output exists.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import analysis
from . import autoedit
from . import engine as e
from . import jobs
from . import motion
from . import social
from . import timeline

MODES = ('auto', 'claude', 'render', 'plan', 'motion')
PACE = {'calm': 0.6, 'balanced': 0.3, 'fast': 0.1}


class Cancelled(BaseException):
    """SIGTERM from the operator. BaseException so per-item error handling cannot swallow it."""


class Worker:
    def __init__(self, job, resume=False):
        self.job = job
        self.resume = resume
        self.cancel = threading.Event()
        self.stage = None
        self.transcripts = None

    # ------------------------------------------------------------------ plumbing

    def on_term(self, *_):
        self.cancel.set()
        if self.stage != 'render':      # the renderer watches the event and stops FFmpeg itself
            raise Cancelled()

    def check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def event(self, agent, action, **data):
        e.event(self.job, agent, action, **data)

    def system(self, action, message, **extra):
        e.append_event(self.job, {'time': time.time(), 'origin': 'system', 'agent': 'director', 'agent_id': 'system',
                                  'action': action, 'message': message, **extra})

    def done(self, stage):
        if not self.resume:
            return False
        state = jobs.state(self.job) or {}
        return state.get('stages', {}).get(stage, {}).get('status') in ('done', 'skipped')

    def begin(self, stage):
        self.check()
        self.stage = stage
        jobs.set_stage(self.job, stage, 'running')

    def end(self, stage, status='done', **info):
        jobs.set_stage(self.job, stage, status, **info)

    # ------------------------------------------------------------------ stages

    @staticmethod
    def videos(request):
        return [f for f in request.get('files') or [] if Path(f).suffix.lower() in e.VIDEO_EXT]

    def analyze(self, request):
        if self.done('analyze'):
            return
        files = self.videos(request)
        if request['mode'] in ('render', 'plan', 'motion') or not files:
            self.end('analyze', 'skipped', reason='not needed for this mode')
            return
        self.begin('analyze')
        finished = []

        def measure(name):
            if self.cancel.is_set():
                return
            self.event('research', 'analysis.started', file=name, progress=int(len(finished) / len(files) * 100),
                       message=f'Analyzing {name}')
            info = analysis.analyze(name)
            finished.append(name)
            self.event('research', 'analysis.finished', file=name, progress=int(len(finished) / len(files) * 100),
                       message=f'{info["duration"]:.1f} s, {len(info["scenes"])} scene changes, {len(info["silences"])} silences')
        # FFmpeg decodes with several threads itself, so only a few files run side by side.
        with ThreadPoolExecutor(max_workers=max(1, min(3, (os.cpu_count() or 2) // 2, len(files)))) as pool:
            try:
                for _ in pool.map(measure, files):
                    self.check()
            except BaseException:
                pool.shutdown(wait=False, cancel_futures=True)
                raise
        if request['mode'] == 'auto':
            self.transcripts = self.transcribe(request)
        self.end('analyze')

    def transcribe(self, request):
        """{file: transcript}. Missing files mean no subtitles for them; never invented."""
        out = {}
        files = self.videos(request)
        if not request.get('transcribe', True):
            self.event('captions', 'transcribe.skipped', message='Transcription was not requested')
            return out
        language = request.get('language')
        for name in files:
            self.check()
            if not analysis.analyze(name)['audio']:
                continue
            self.event('captions', 'transcribe.started', file=name, message=f'Transcribing {name} locally')
            try:
                out[name] = analysis.transcribe(name, None if language in (None, 'auto') else language,
                                                allow_download=request.get('allow_model_download') is True)
            except analysis.TranscriptionUnavailable as ex:
                self.event('captions', 'transcribe.unavailable', file=name, message=str(ex)[:300])
                break
            except Exception as ex:
                self.event('captions', 'transcribe.failed', file=name, message=f'Transcription failed: {str(ex)[:200]}')
                continue
            self.event('captions', 'transcribe.finished', file=name,
                       message=f'{len(out[name]["segments"])} segment(s), language {out[name]["language"]}')
        if out:
            (e.job_dir(self.job) / 'transcripts.json').write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
        return out

    def assemble(self, request):
        pace = request.get('pace')
        pace = PACE.get(pace, pace if isinstance(pace, (int, float)) else 0)
        autoedit.assemble(self.job, request['files'], brief=request.get('brief', ''), style=request.get('style') or 'auto',
                          fmt=request.get('format') or '9:16', target=request.get('duration', 30),
                          language=request.get('language') or 'auto', transcripts=self.transcripts,
                          pace=max(0.0, min(2.0, float(pace))),
                          cut_pace=request.get('pace') if request.get('pace') in PACE else None)

    def edit(self, request):
        mode = request['mode']
        if self.done('edit') and timeline.path(self.job).is_file():
            return
        if mode == 'auto':
            self.begin('plan')
            if self.transcripts is None:       # resumed after analyze: served from the cache
                self.transcripts = self.transcribe(request)
            self.end('plan', method='heuristic')
            self.begin('edit')
            self.assemble(request)
        elif mode == 'claude':
            from .claude_bridge import run_agents
            self.begin('plan')
            self.end('plan', method='claude agents')
            self.begin('edit')
            run_agents(self.job, request, cancel_event=self.cancel)
        elif mode == 'motion':
            self.begin('plan')
            spec = motion.validate_spec(request.get('motion'))
            self.end('plan', method='motion scene plan')
            self.begin('edit')
            motion.build(self.job, spec, {'origin': 'stage', 'agent': 'motion'}, cancel_event=self.cancel)
        elif mode == 'plan':
            plan = request.get('plan')
            if not isinstance(plan, dict):
                raise ValueError('Plan mode needs a plan')
            e.verify_plan(plan)
            self.begin('plan')
            (e.job_dir(self.job) / 'plan.json').write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding='utf-8')
            self.end('plan', method='supplied plan')
            self.begin('edit')
            timeline.create(self.job, timeline.from_plan(self.job, plan), {'origin': 'stage', 'agent': 'editor'})
        else:
            timeline.load(self.job)
            self.end('plan', 'skipped', reason='rendering the existing timeline')
            self.end('edit', 'skipped', reason='rendering the existing timeline')
            return
        self.end('edit', version=timeline.load(self.job)['version'])

    def motion_copy(self, request):
        """Template copy from the typed lines. No cover text: the type is already in the picture."""
        tl = timeline.load(self.job)
        if tl['meta'].get('post_caption') or not tl['tracks']['video']:
            return
        spec = motion.validate_spec(request.get('motion'))
        data = social.package_copy(tl, ' '.join(spec['lines']))
        cta = spec['cta'] or data['cta']
        timeline.apply_op(self.job, {'op': 'set_meta', 'post_caption': data['post_caption'].replace(data['cta'], cta),
                                     'cta': cta},
                          {'origin': 'stage', 'agent': 'scriptwriter', 'agent_id': 'stage:scriptwriter'})

    def social_copy(self, request):
        if request['mode'] == 'motion':
            return self.motion_copy(request)
        if request['mode'] not in ('auto', 'claude'):
            return
        tl = timeline.load(self.job)
        if tl['meta'].get('post_caption') or not tl['tracks']['video']:
            return
        social.apply(self.job, brief=request.get('brief', ''))

    def render(self, request):
        previous = (jobs.state(self.job) or {}).get('stages', {}).get('render', {})
        if self.done('render') and previous.get('output') and (e.OUTPUT / previous['output']).is_file():
            return previous
        from .render import Cancelled as RenderCancelled, render_timeline
        self.begin('render')
        try:
            result = render_timeline(self.job, request.get('quality') or 'preview',
                                     encoder=request.get('encoder') or 'auto', cancel_event=self.cancel)
        except RenderCancelled:
            raise Cancelled() from None
        info = {'output': result['output'], 'cover': result.get('cover'), 'artifacts': result.get('artifacts', []),
                'checks_failed': [k for k, c in (result.get('qa') or {}).get('checks', {}).items() if not c.get('pass')]}
        self.end('render', **info)
        return info

    def verify(self, result):
        self.begin('qa')
        output = e.OUTPUT / result['output']
        if not output.is_file() or not output.stat().st_size:
            raise RuntimeError('The renderer reported success but the output file is missing or empty')
        meta = e.probe(output)
        self.end('qa', duration=meta['duration'], width=meta['width'], height=meta['height'],
                 checks_failed=result.get('checks_failed', []))
        self.begin('package')
        missing = [n for n in result.get('artifacts', []) if not (e.OUTPUT / n).is_file()]
        if missing:
            raise RuntimeError('Missing export files: ' + ', '.join(missing[:5]))
        self.end('package', artifacts=result.get('artifacts', []))

    # ------------------------------------------------------------------ run

    def run(self):
        request = json.loads((e.job_dir(self.job) / 'request.json').read_text(encoding='utf-8'))
        request['mode'] = {'baseline': 'auto'}.get(request.get('mode'), request.get('mode'))
        if not self.resume:
            jobs.reset_stages(self.job)
        jobs.set_status(self.job, 'running', pid=os.getpid())
        self.system('job.resumed' if self.resume else 'job.started',
                    'Production resumed' if self.resume else 'Production started')
        try:
            if request['mode'] not in MODES:
                raise ValueError('Unknown mode')
            self.analyze(request)
            self.edit(request)
            self.social_copy(request)
            result = self.render(request)
            self.verify(result)
        except (Cancelled, KeyboardInterrupt):
            return self.cancelled()
        except SystemExit:
            # claude_bridge turns SIGTERM into SystemExit after killing its child.
            return self.cancelled()
        except Exception as ex:
            if self.cancel.is_set():
                return self.cancelled()
            message = (str(ex) or type(ex).__name__)[:300]
            if self.stage:
                jobs.set_stage(self.job, self.stage, 'failed', error=message)
            jobs.set_status(self.job, 'failed', error=message, pid=None)
            self.system('job.failed', message, stage=self.stage)
            print(f'Job failed: {message}', file=sys.stderr)
            return 1
        jobs.set_status(self.job, 'done', pid=None, output=result['output'])
        self.system('job.complete', 'Export ready', output=result['output'])
        return 0

    def cancelled(self):
        if self.stage:
            jobs.set_stage(self.job, self.stage, 'cancelled')
        jobs.set_status(self.job, 'cancelled', pid=None)
        self.system('job.cancelled', 'Production stopped by operator', stage=self.stage)
        return 130


def main(job, resume=False):
    worker = Worker(job, resume)
    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGTERM, worker.on_term)
    try:
        return worker.run()
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


if __name__ == '__main__':
    args = sys.argv[1:]
    if not args or len(args) > 2 or (len(args) == 2 and args[1] != '--resume'):
        print('usage: python -m studio.worker <job> [--resume]', file=sys.stderr)
        sys.exit(2)
    sys.exit(main(args[0], resume=len(args) == 2))
