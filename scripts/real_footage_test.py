#!/usr/bin/env python3
"""End-to-end check on real, public-domain footage: raw clips in, finished 1080x1920 MP4 out.

Downloads short excerpts of two NASA videos and, on first use, the faster-whisper model (``--allow-network``), runs
the normal ``./vidrok assemble`` command and then checks the finished file itself: size, technical QA, and that a
fresh transcription of the output says what the burned-in captions say. Writes report.json and a contact sheet.

Footage: NASA's Goddard Space Flight Center / Scientific Visualization Studio, public domain. NASA does not endorse
this project, and the excerpts must not be used to suggest that it does.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio import analysis, jobs, timeline  # noqa: E402
from studio import engine as e  # noqa: E402

SVS = 'https://svs.gsfc.nasa.gov/vis/a010000'
SOURCES = {     # name: (url, start, seconds, page)
    'nasa-iss-interview.mp4': (f'{SVS}/a013800/a013868/ISS_HIGH_DEF_FEED.mp4', 100, 150, 'https://svs.gsfc.nasa.gov/13868'),
    'nasa-crew-broll.mp4': (f'{SVS}/a013900/a013943/Crew3_broll_1.mp4', 12, 24, 'https://svs.gsfc.nasa.gov/13943'),
}
BENCH = ('import json,sys,time;from pathlib import Path;from studio import engine as e, analysis, reframe;'
         'e.INPUT=Path(sys.argv[1]);e.CACHE=Path(sys.argv[2]);t=time.time();'
         '[(analysis.analyze(n),reframe.track(n)) for n in sys.argv[3:]];print(round(time.time()-t,2))')


def words(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def fetch(name):
    url, start, seconds, _ = SOURCES[name]
    target = e.INPUT / name
    if not target.is_file():
        print(f'Fetching {seconds} s of {url}', flush=True)
        part = target.with_name('part-' + name)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(start), '-i', url, '-t', str(seconds), '-map', '0:v:0', '-map', '0:a:0?',
                        '-c', 'copy', '-movflags', '+faststart', str(part)], check=True, timeout=900)
        part.rename(target)
    return target


def bench(root, out, label):
    cache = out / f'bench-{label}'
    shutil.rmtree(cache, ignore_errors=True)
    r = subprocess.run([sys.executable, '-c', BENCH, str(e.INPUT), str(cache), *SOURCES], cwd=root, check=True, capture_output=True, text=True)
    shutil.rmtree(cache, ignore_errors=True)
    return float(r.stdout.split()[-1])


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--allow-network', action='store_true', help='permit the downloads described above')
    p.add_argument('--duration', type=int, default=30)
    p.add_argument('--out', type=Path, default=ROOT / 'output' / 'real-footage-test')
    p.add_argument('--baseline', type=Path, help='checkout of an older version to compare analysis time with')
    args = p.parse_args()
    if not args.allow_network:
        p.error('this test downloads NASA footage and a speech model; pass --allow-network to permit that')
    args.out.mkdir(parents=True, exist_ok=True)
    e.INPUT.mkdir(exist_ok=True)
    for name in SOURCES:
        fetch(name)
    os.environ['ZIMI_ALLOW_MODEL_DOWNLOAD'] = '1'
    model = time.time()
    analysis.transcribe('nasa-crew-broll.mp4', 'en', allow_download=True)       # loads or downloads the model once
    model = round(time.time() - model, 1)
    shutil.rmtree(e.CACHE, ignore_errors=True)

    benchmark = {'analysis_seconds': bench(ROOT, args.out, 'current')}
    if args.baseline:
        benchmark['analysis_seconds_baseline'] = bench(args.baseline, args.out, 'baseline')
    before = set(p.name for p in e.PROJECTS.glob('*')) if e.PROJECTS.is_dir() else set()
    started = time.time()
    run = subprocess.run([str(ROOT / 'vidrok'), 'assemble', *SOURCES, '--duration', str(args.duration), '--quality', 'full', '--language', 'en'], cwd=ROOT)
    total = round(time.time() - started, 1)
    job = next((n for n in {p.name for p in e.PROJECTS.glob('*')} - before if re.fullmatch('[a-f0-9]{12}', n)), None)
    if run.returncode or not job:
        for path in [*(e.PROJECTS / (job or 'none')).glob('*.json*'), *e.OUTPUT.glob(f'{job}.*')]:
            shutil.copy(path, args.out)         # keep the evidence
        print(f'FAIL: vidrok assemble ended with {run.returncode}')
        return 1

    events = [json.loads(x) for x in (e.PROJECTS / job / 'events.jsonl').read_text().splitlines()]
    stages, begun = {}, {}
    for ev in events:
        if ev['action'] == 'job.stage':
            if ev['status'] == 'running':
                begun[ev['stage']] = ev['time']
            elif ev['stage'] in begun:
                stages[ev['stage']] = round(ev['time'] - begun[ev['stage']], 1)
    video = e.OUTPUT / f'{job}.mp4'
    qa = json.loads((e.OUTPUT / f'{job}.qa.json').read_text())
    tl = timeline.load(job)
    info = e.probe(video)

    check_name = f'check-{job}.mp4'         # transcribe the finished video, not the source
    shutil.copy(video, e.INPUT / check_name)
    try:
        heard = words(' '.join(s['text'] for s in analysis.transcribe(check_name, 'en')['segments']))
    finally:
        (e.INPUT / check_name).unlink()
    shown = words(' '.join(c['text'] for c in tl['tracks']['captions']))
    match = round(difflib.SequenceMatcher(None, shown, heard, autojunk=False).ratio(), 3)
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(video), '-vf', f'fps=12/{info["duration"]:.3f},scale=270:-2,tile=6x2', '-frames:v', '1',
                    '-q:v', '3', str(args.out / 'contact-sheet.jpg')], check=True)
    for suffix in ('mp4', 'jpg', 'srt', 'txt', 'qa.json'):
        if (e.OUTPUT / f'{job}.{suffix}').is_file():
            shutil.copy(e.OUTPUT / f'{job}.{suffix}', args.out / f'demo.{suffix}')
    for name in ('events.jsonl', 'decisions.json', 'timeline.json'):
        shutil.copy(e.PROJECTS / job / name, args.out / name)

    checks = {
        'size 1080x1920': (info['width'], info['height']) == (1080, 1920),
        'technical QA': qa['pass'],
        'job done': jobs.state(job)['status'] == 'done',
        f'length close to {args.duration} s': args.duration * 0.75 <= info['duration'] <= args.duration + 1.5,
        'several cuts': len(tl['tracks']['video']) >= 3,
        'captions present': len(tl['tracks']['captions']) >= 8,
        'captions match the speech in the finished video (>= 0.85)': match >= 0.85,
    }
    report = {
        'job': job, 'checks': checks, 'pass': all(checks.values()), 'mode': 'auto (local pipeline, no Claude agents)',
        'output': {k: info[k] for k in ('duration', 'width', 'height', 'codec')} | {'bytes': video.stat().st_size, 'lufs': qa['lufs'], 'true_peak': qa['true_peak']},
        'edit': {'clips': len(tl['tracks']['video']), 'broll': len(tl['tracks']['overlay']), 'captions': len(tl['tracks']['captions']),
                 'titles': [t['text'] for t in tl['tracks']['text']], 'moving_crops': sum(bool((c.get('reframe') or {}).get('path')) for c in tl['tracks']['video']),
                 'transitions': [c['transition']['type'] for c in tl['tracks']['video'] if c['transition']['type'] != 'cut'], 'audio_master': tl['audio_master']},
        'caption_match': match, 'captions_text': ' '.join(shown), 'heard_text': ' '.join(heard),
        'seconds': {'total': total, 'model_load_or_download': model, 'stages': stages}, 'benchmark': benchmark,
        'machine': {'cpus': os.cpu_count(), 'system': platform.platform(), 'python': platform.python_version(),
                    'ffmpeg': subprocess.run(['ffmpeg', '-version'], capture_output=True, text=True).stdout.split('\n')[0]},
        'sources': {n: {'url': u, 'start': a, 'seconds': s, 'page': page, 'license': 'NASA, public domain'} for n, (u, a, s, page) in SOURCES.items()},
    }
    (args.out / 'report.json').write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(report, indent=1, ensure_ascii=False))
    print('PASS' if report['pass'] else 'FAIL: ' + ', '.join(k for k, ok in checks.items() if not ok))
    return 0 if report['pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
