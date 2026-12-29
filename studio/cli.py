"""``zimi`` command line: the same job pipeline the web UI and the MCP server use.

No Claude involved: ``motion`` and ``assemble`` are the deterministic local modes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from . import engine as e
from . import jobs
from . import runner
from . import server
from . import timeline
from .catalog import list_styles


def parser():
    p = argparse.ArgumentParser(prog='zimi', description='ZIMI Studio: local video editor (Python + FFmpeg).')
    sub = p.add_subparsers(dest='cmd', required=True, metavar='command')

    def quality(a):
        a.add_argument('--quality', choices=('preview', 'full'), default='preview', help='default: preview')

    def fmt(a):
        a.add_argument('--format', choices=tuple(timeline.FORMATS), default='9:16', help='default: 9:16')

    a = sub.add_parser('serve', help='start the web UI')
    a.add_argument('--port', type=int, default=8765)
    a.add_argument('--host', default=None, help='loopback by default; other addresses need ZIMI_CONTAINER=1 or ZIMI_ALLOW_LAN=1')
    sub.add_parser('styles', help='list style ids')
    sub.add_parser('media', aliases=['inspect'], help='list files in input/')
    a = sub.add_parser('motion', help='make a text-only motion video')
    a.add_argument('--line', action='append', required=True, help='one scene of text; repeat for more')
    a.add_argument('--cta', default='')
    a.add_argument('--palette', default='red', help='red, mono or cream')
    a.add_argument('--sound', default='sfx', help='sfx, sfx+bed or none')
    a.add_argument('--beat', type=float, default=2.2, help='seconds per scene (default 2.2)')
    a.add_argument('--language', choices=('uz', 'en', 'ru'), default='uz')
    fmt(a)
    quality(a)
    a = sub.add_parser('assemble', help='cut files from input/ into one video (local heuristics)')
    a.add_argument('files', nargs='+', metavar='FILE', help='file name in input/')
    a.add_argument('--style', default='auto')
    a.add_argument('--duration', type=float, default=30)
    a.add_argument('--language', choices=('auto', 'uz', 'en', 'ru'), default='auto')
    fmt(a)
    quality(a)
    a = sub.add_parser('render', help='render an existing project')
    a.add_argument('job')
    quality(a)
    a = sub.add_parser('status', help='status and QA of a project')
    a.add_argument('job')
    sub.add_parser('projects', help='list projects')
    return p


def _line(job):
    """One short description of where the job is."""
    report = runner.report(job)
    stage = report.get('stage') or 'starting'
    text = f'{report["status"]:8} {stage}'
    if stage == 'render' and report.get('progress') is not None:
        text += f' {report["progress"]}%'
    return text


def follow(job):
    """Run the queued job's worker in the foreground with a progress line."""
    tty = sys.stdout.isatty()
    print(f'job {job}', flush=True)
    proc = runner.spawn(job)  # same process group: Ctrl+C reaches the worker, which records the cancel
    last = ''
    while True:
        try:
            done = proc.poll() is not None
            line = _line(job)
            if line != last:
                print(('\r\033[K' if tty else '') + line, end='' if tty else '\n', flush=True)
                last = line
            if done:
                break
            time.sleep(0.3)
        except KeyboardInterrupt:
            proc.wait()
    if tty:
        print()
    report = runner.report(job)
    if proc.returncode or report['status'] != 'done':
        print(f'Failed: {report.get("error") or report["status"]} (log: projects/{job}/worker.log)', file=sys.stderr)
        return proc.returncode or 1
    qa = report.get('qa') or {}
    print(f'Output: {report["output"]}')
    print('QA: ' + ('PASS' if qa.get('pass') else 'FAIL ' + ', '.join(qa.get('failed') or ['no report'])))
    if qa.get('warnings'):
        print('QA warnings: ' + ', '.join(qa['warnings']))
    return 0


def run_new(request):
    if runner.running_job():
        raise runner.RunnerError(f'Another render is running (job {runner.running_job()}).')
    job = jobs.create(request)
    jobs.set_status(job, 'queued', pid=None, queued_at=time.time())
    return follow(job)


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    try:
        if args.cmd == 'serve':
            server.serve(args.port, args.host)
        elif args.cmd == 'styles':
            print(json.dumps(list_styles(), indent=2, ensure_ascii=False))
        elif args.cmd in ('media', 'inspect'):
            print(json.dumps([{k: m.get(k) for k in ('name', 'kind', 'duration', 'width', 'height', 'audio')}
                              for m in server.media_list()], indent=2, ensure_ascii=False))
        elif args.cmd == 'motion':
            if e.INPUT.exists() and not os.access(e.INPUT, os.W_OK):
                raise ValueError('Motion generates clips in input/. Use the writable editor service or native CLI; the offline renderer keeps input read-only.')
            return run_new(server.validate_motion({
                'lines': args.line, 'cta': args.cta, 'palette': args.palette, 'sound': args.sound, 'beat': args.beat,
                'language': args.language, 'format': args.format, 'quality': args.quality}))
        elif args.cmd == 'assemble':
            files = [Path(f).name if Path(f).resolve().parent == e.INPUT.resolve() else f for f in args.files]
            return run_new(server.validate_request({
                'mode': 'auto', 'files': files, 'style': args.style, 'format': args.format, 'duration': args.duration,
                'language': args.language, 'quality': args.quality, 'transcribe': True}))  # local only
        elif args.cmd in ('render', 'status'):
            if not re.fullmatch(r'[a-f0-9]{12}', args.job) or not (e.PROJECTS / args.job).is_dir():
                raise runner.RunnerError('No such project; see "zimi projects"')
            if args.cmd == 'status':
                print(json.dumps(runner.report(args.job), indent=2, ensure_ascii=False))
            else:
                runner.queue(args.job, runner.render_request(args.job, args.quality))
                return follow(args.job)
        elif args.cmd == 'projects':
            for row in runner.projects():
                print(f'{row["job"]}  {row["status"]:11} {row["updated"]}  {row["format"] or "-":5} '
                      f'{row["clips"]:3} clips  {" ".join(row["outputs"])}')
    except (ValueError, server.ApiError) as ex:
        p.error(str(ex))
    return 0


if __name__ == '__main__':
    sys.exit(main())
