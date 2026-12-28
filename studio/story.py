"""Story-mode planning for footage with little or no speech, and brief title lines.

A heuristic over position, scene bounds, motion, sharpness, exposure and saliency stability. It does
not understand content: "acts" are positions in the source, on the assumption that the footage is
already roughly in story order. Shots stay chronological; only one hook may be moved to the front.
"""
from __future__ import annotations

import re
import statistics
import subprocess
import unicodedata
from functools import lru_cache

from . import reframe

SPEECH_RATIO = 0.1          # below this (or unknown) the footage is planned as a story
ACTS = (('setup', 0.25), ('conflict', 0.30), ('climax', 0.30), ('resolution', 0.15))
# Cuts sit on a beat grid. All numbers except bpm are beats: hook, per-act shot pattern, final shot.
PACES = {
    'fast': {'bpm': 120, 'hook': 3, 'final': 5, 'min': 2, 'max': 5,
             'acts': ((5, 4), (4, 4, 3), (3, 3, 2), (4,))},
    'balanced': {'bpm': 100, 'hook': 3, 'final': 6, 'min': 3, 'max': 6,
                 'acts': ((5, 4), (4, 5, 4), (3, 4, 3), (5,))},
    'calm': {'bpm': 90, 'hook': 5, 'final': 7, 'min': 4, 'max': 10,
             'acts': ((7, 6), (6, 7), (6, 5), (6,))},
}
BACKGROUND = 0.36           # subject density under this is a mostly-background picture
RAMP_AVERAGE = 1.3
MARGIN = 0.4                # a cut inside a scene stays this far from a scene change
HEAD = 0.05                 # share of a long source skipped at the start (title cards, empty establishing shots)
EDGE = 0.05                 # guard when a shot ends exactly on a scene change
TITLE_PRESETS = ('kinetic-slam', 'title', 'title-pop', 'headline-slam', 'highlight-box', 'outline-big')
MAX_TITLES = 12

_QUOTED = re.compile(r'"([^"\n]+)"|“([^”\n]+)”|«([^»\n]+)»|„([^“”\n]+)[“”]')
_MARKER = re.compile(r'(?i)(?<!\w)(matn(?:lar)?|text|titles?|текст|титры|sarlavha(?:lar)?)\s*[:：]')
CREDIT = re.compile(r'(?i)©|\(c\)\s*\w|\bcc[ -]?(by|0)\b|creative commons')
_INSTRUCTION = re.compile(
    r"(?i)\b(instagram|tiktok|youtube|reels?|shorts|video|montaj|mosla|yig|qil\w*|kesim\w*|soniya\w*|hook|trend|"
    r"assemble|make|create|edit|cut|second\w*|please|сделай\w*|смонтир\w*|видео|ролик\w*|секунд\w*|монтаж|рилс)\b")


# --------------------------------------------------------------------------- titles

def title_lines(brief):
    """Explicit on-screen lines: quoted whole lines, or what follows "Matn:" / "Text:" / "Titles:"."""
    brief = str(brief or '')
    marker = _MARKER.search(brief)
    if marker:
        tail = brief[marker.end():]
        quoted = [next(g for g in m.groups() if g is not None) for m in _QUOTED.finditer(tail)]
        if quoted:
            out = quoted
        else:
            out = []
            for line in tail.split('\n'):
                line = line.strip().lstrip('-•*').strip()
                if not line:
                    if out:
                        break
                    continue
                if CREDIT.search(line):
                    break
                out.append(line)
    else:
        out = []
        for line in brief.split('\n'):
            m = _QUOTED.fullmatch(line.strip().rstrip(',;'))
            if m:
                out.append(next(g for g in m.groups() if g is not None))
    out = [' '.join(x.split())[:160] for x in out]
    return [x for x in out if x][:MAX_TITLES]


def brief_hook(brief):
    """(title, reason) from the brief's first sentence when it reads as a title, not an instruction."""
    text = str(brief or '').strip()
    if not text:
        return '', 'the brief is empty'
    first = re.split(r'(?<=[.?!…])\s+|\n', text)[0]
    first = ' '.join(first.split()).strip(' "“”«»').rstrip(' .,;:')
    if not first or len(first) > 40:
        return '', 'the brief has no title lines and its first sentence is longer than 40 characters'
    if len(first.split()) < 2 or _INSTRUCTION.search(first) or CREDIT.search(first) or ':' in first:
        return '', 'the brief has no title lines and its first sentence is an instruction or credit, not a title'
    return first, 'first sentence of the brief'


@lru_cache(maxsize=256)
def _drawable(char):
    """True unless fontconfig says no outline font has this glyph (libass cannot draw colour bitmaps)."""
    try:
        out = subprocess.run(['fc-list', f':charset={ord(char):x}', 'file'], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return True
    return out.returncode != 0 or any('coloremoji' not in ln.lower() for ln in out.stdout.splitlines())


def drawable_text(text):
    """(text without symbols no usable font can draw, removed characters)."""
    keep, gone = [], []
    for ch in text:
        symbol = unicodedata.category(ch) == 'So' and ord(ch) > 0x2100
        (gone if symbol and not _drawable(ch) else keep).append(ch)
    if gone:
        keep = [c for c in keep if c not in '\u200d\ufe0f']
    return ' '.join(''.join(keep).split()), ''.join(gone)


# --------------------------------------------------------------------------- shots

def cut_pace(pace, style_seconds):
    if pace in PACES:
        return pace
    return 'fast' if style_seconds <= 2.5 else 'balanced' if style_seconds <= 4 else 'calm'


def _span(info, key, a, b):
    step = info.get('sample_interval', 0.5)
    values = info.get(key) or []
    if not values:
        return []
    i = min(len(values) - 1, int(a / step + 0.999))
    return values[i:max(i + 1, int(b / step + 0.999))]


def credit_roll(info):
    """Start of a long, dark, quiet final scene in the second half (an end-credit roll), or None."""
    bounds = [0.0, *info['scenes'], info['duration']]
    motion = sorted(info['motion'])
    p90 = motion[int(0.9 * (len(motion) - 1))] if motion else 0
    for a, b in zip(bounds[:-1], bounds[1:]):
        if b - a > 45 and a > info['duration'] * 0.5:
            bright, moving = _span(info, 'brightness', a, b), _span(info, 'motion', a, b)
            if bright and statistics.mean(bright) < 0.3 and statistics.mean(moving) < 0.6 * p90:
                return a
    return None


def _stability(info, a, b):
    """(0..1 steadiness of the saliency centre, median x, median y)."""
    points = _span(info, 'focus_samples', a, b)
    if not points:
        return 0.5, 0.5, 0.5
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    spread = statistics.pstdev(xs) if len(xs) > 1 else 0.0
    return max(0.0, 1 - spread / 0.12), round(statistics.median(xs), 3), round(statistics.median(ys), 3)


def _rate(info, data, a, b, norm, fraction):
    motion = _span(info, 'motion', a, b)
    bright = statistics.mean(_span(info, 'brightness', a, b) or [0.5])
    steady, x, y = _stability(info, a, b)
    density, conc = reframe.presence(data, a, b, fraction)
    scores = {'subject': round(1.6 * min(1.0, density / 0.7), 3),
              'concentration': round(0.4 * min(1.0, conc / 0.6), 3),
              'motion': round(min(1.0, statistics.mean(motion or [0]) / norm[0]), 3) if norm[0] else 0.0,
              'sharpness': round(0.5 * min(1.0, statistics.mean(_span(info, 'sharpness', a, b) or [0]) / norm[1]), 3)
              if norm[1] else 0.0,
              'stable_focus': round(0.2 * steady, 3),
              'exposure': round(0.4 * max(0.0, 1 - abs(bright - 0.5) * 2), 3)}
    return scores, bright, {'x': x, 'y': y}, density


def _pieces(info, end, begin=0.0):
    """Scene-bounded spans without black or frozen stretches, clipped to ``begin``..``end``."""
    bounds = [0.0, *info['scenes'], info['duration']]
    holes = sorted([*info.get('black', []), *info.get('frozen', [])])
    out = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        a, b = max(a, begin), min(b, end)
        t = a
        for ha, hb in holes:
            if hb <= t or ha >= b:
                continue
            if ha > t:
                out.append((t, ha))
            t = max(t, hb)
        if b > t:
            out.append((t, b))
    return out


def _candidates(info, data, end, typical, shortest, norm, fraction, begin=0.0, dense=False):
    """Non-overlapping shot slots. ``lo_t``/``hi_t`` bound the source a shot may use."""
    out = []
    for scene, (a, b) in enumerate(_pieces(info, end, begin)):
        if b - a >= typical + 2 * MARGIN:
            first, last = a + MARGIN, b - MARGIN
        else:
            first, last = a, b - EDGE
        if last - first < shortest - 1e-6:
            continue
        length = min(typical, last - first)
        options, t = [], first
        while t + length <= last + 1e-6:
            scores, bright, focus, density = _rate(info, data, t, t + length, norm, fraction)
            options.append((sum(scores.values()), t, scores, bright, focus, density))
            t += 0.25
        most = max(1, int((b - a) / (length if dense else max(5.0, length * 3))))
        gap = 0.0 if dense else 1.0
        picked = []
        for total, t, scores, bright, focus, density in sorted(options, key=lambda o: (-o[0], o[1])):
            if len(picked) >= most:
                break
            if any(t < p['start'] + length + gap - 1e-6 and p['start'] < t + length + gap - 1e-6 for p in picked):
                continue
            picked.append({'start': t, 'end': t + length, 'score': round(total, 3), 'scores': scores, 'brightness': bright,
                           'focus': focus, 'density': density, 'scene': scene, 'lo_t': first, 'hi_t': last})
        picked.sort(key=lambda p: p['start'])
        for p, q in zip(picked, picked[1:]):
            mid = (p['end'] + q['start']) / 2
            p['hi_t'], q['lo_t'] = mid, mid
        out += picked
    return out


def slots(total, pace):
    """[beats per shot] for each act; the hook and the final shot are separate."""
    spec = PACES[pace]
    rest = max(0, total - spec['hook'] - spec['final'])
    budgets = [round(rest * w) for w in (0.26, 0.32, 0.32)]
    budgets.append(max(0, rest - sum(budgets)))
    if budgets[3] < spec['min']:            # too short for a shot of its own besides the final one
        budgets[2], budgets[3] = budgets[2] + budgets[3], 0
    out = []
    for pattern, budget in zip(spec['acts'], budgets):
        got, i = [], 0
        while budget - sum(got) >= spec['min']:
            got.append(min(pattern[i % len(pattern)], budget - sum(got)))
            i += 1
        left = budget - sum(got)
        for k in range(len(got) - 1, -1, -1):
            add = min(left, spec['max'] - got[k])
            got[k] += add
            left -= add
        if left and not got:
            got = [left]
        out.append(got)
    return out


def _room(c, beat):
    """Whole beats the slot can hold."""
    return int((c['hi_t'] - c['lo_t']) / beat + 1e-6)


def _place(c, seconds):
    """Put ``seconds`` of source around the rated moment, inside the slot."""
    mid = (c['start'] + c['end']) / 2
    a = max(c['lo_t'], min(mid - seconds / 2, c['hi_t'] - seconds))
    c['start'] = round(a, 3)
    c['end'] = round(c['start'] + seconds, 3)


def _take(pool, chosen, count, gap):
    """Up to ``count`` best of ``pool``: first one per scene and spread out, then relaxed."""
    got = []
    for distinct, spread in ((True, gap), (True, 0.0), (False, 0.0)):
        for c in sorted(pool, key=lambda c: (-c['score'], c['pos'])):
            if len(got) >= count:
                return got
            have = chosen + got
            if c in have or (distinct and any(c['key'] == o['key'] for o in have)):
                continue
            if spread and any(abs(c['pos'] - o['pos']) < spread for o in have):
                continue
            got.append(c)
    return got


def plan(files, infos, target, pace, limitations, tracks, fraction, ramps=True):
    """Return (units in play order, unused candidates, story report).

    ``tracks`` is {file: reframe.track()}; ``fraction`` {file: share of the width a crop keeps}.
    ``ramps`` False forbids speed ramps (some source may contain speech: not transcribed, or words found).
    """
    spec = PACES[pace]
    beat = 60.0 / spec['bpm']
    total_beats = max(1, round(target / beat))
    per_act = slots(total_beats, pace)
    hook_beats = spec['hook'] if total_beats >= 4 * spec['hook'] else 0
    final_beats = min(spec['final'], total_beats - hook_beats)
    needed = sum(map(len, per_act)) + 1 + bool(hook_beats)
    shortest = spec['min'] * beat
    typical = 3 * beat

    def gather(dense, short):
        offsets, total_length, pool, excluded = [], 0.0, [], []
        for fi, name in enumerate(files):
            info = infos[name]
            end = info['duration']
            roll = credit_roll(info)
            if roll is not None:
                excluded.append({'file': name, 'start': round(roll, 3), 'end': info['duration'],
                                 'reason': 'long dark quiet final scene (looks like an end-credit roll); it and what '
                                           'follows were left out'})
                end = roll
            begin = HEAD * info['duration'] if info['duration'] > 120 else 0.0
            if begin:
                excluded.append({'file': name, 'start': 0.0, 'end': round(begin, 3),
                                 'reason': 'opening of a long source (usually titles or empty establishing shots)'})
            motion = sorted(_span(info, 'motion', 0, end))
            sharp = sorted(_span(info, 'sharpness', 0, end))
            norm = [v[int(0.9 * (len(v) - 1))] if v else 0 for v in (motion, sharp)]
            found = _candidates(info, tracks[name], end, typical, short, norm, fraction[name], begin, dense)
            for c in found:
                c.update(file=name, file_index=fi, pos=total_length + c['start'], key=(fi, c['scene']))
            pool += [c for c in found if c['brightness'] >= 0.12]
            offsets.append(total_length)
            total_length += end
        return pool, excluded, total_length

    pool, excluded, total_length = gather(False, shortest)
    if len(pool) < needed:
        pool, excluded, total_length = gather(True, shortest)
    if len(pool) < needed // 2:
        pool, excluded, total_length = gather(True, min(0.8, shortest))
        if pool:
            limitations.append(f'Few scenes are long enough for {shortest:.1f} s shots; shorter ones were used.')
    if not pool:
        raise ValueError('No usable moments found in the supplied footage')

    bounds, t = [], 0.0
    for act, share in ACTS:
        bounds.append((act, t, t + share * total_length))
        t += share * total_length
    for c in pool:
        middle = c['pos'] + (c['end'] - c['start']) / 2
        c['act'] = next((i for i, (_, a, b) in enumerate(bounds) if middle < b), len(ACTS) - 1)

    subjects = [c for c in pool if c['density'] >= BACKGROUND]
    background = len(pool) - len(subjects)
    if len(subjects) < needed:
        weak = sorted((c for c in pool if c['density'] < BACKGROUND), key=lambda c: -c['score'])
        subjects += weak[:needed - len(subjects)]
        if weak:
            limitations.append('Some shots show mostly background; there were not enough with a clear subject.')

    hook = None
    if hook_beats:
        late = [c for c in subjects if c['act'] in (1, 2) and _room(c, beat) >= hook_beats]
        if late:
            hook = max(late, key=lambda c: (2 * c['density'] + c['scores']['concentration'] + c['scores']['motion']
                                            + c['scores']['sharpness'], -c['pos']))
    chosen = [hook] if hook else []
    body = []
    # The last shot carries the final title, so it needs room for the longer beat: pick it first.
    late = [c for c in subjects if c['act'] >= 2 and c is not hook and _room(c, beat) >= final_beats]
    final = max(late, key=lambda c: (c['act'], c['score'] + c['density'] + c['pos'] / total_length, c['pos'])) if late else None
    if final:
        final['beats'] = final_beats
        chosen.append(final)
    for i, (_, a, b) in enumerate(bounds):
        want = list(per_act[i]) + ([final_beats] if i == len(ACTS) - 1 and not final else [])
        members = [c for c in subjects if c['act'] == i and _room(c, beat) >= spec['min']
                   and (not final or c['pos'] < final['pos'])]
        got = _take(members, chosen, len(want), (b - a) / (max(1, len(want)) * 2.5))
        got.sort(key=lambda c: (c['file_index'], c['start']))
        chosen += got
        if i == len(ACTS) - 1 and not final:
            want = want[len(want) - len(got):]
        for c, beats in zip(got, want):
            c['beats'] = min(beats, max(1, _room(c, beat)))
        body += got
    if final:
        body.append(final)
    if hook:
        hook['beats'] = hook_beats

    def missing():
        return total_beats - sum(c['beats'] for c in chosen)

    # Keep the total on the grid: lengthen shots with room, then add more moments.
    while missing() >= spec['min']:
        extra = _take([c for c in subjects if _room(c, beat) >= spec['min'] and (not final or c['pos'] < final['pos'])],
                      chosen, 1, total_length / (needed * 3))
        if not extra:
            break
        extra[0]['beats'] = min(missing(), max(spec['min'], 3), _room(extra[0], beat))
        chosen += extra
        body += extra
    grew = True
    while missing() > 0 and grew:
        grew = False
        for c in sorted(body, key=lambda c: -c['score']):
            if missing() > 0 and c['beats'] < min(spec['max'], _room(c, beat)):
                c['beats'] += 1
                grew = True
    body.sort(key=lambda c: (c['file_index'], c['start']))
    while missing() < 0 and body:
        longest = max(body[:-1] or body, key=lambda c: c['beats'])
        if longest['beats'] <= 1:
            break
        longest['beats'] -= 1

    # Speed ramps (1.8x settling to 0.8x, 1.3x on average) on the one or two busiest shots.
    if ramps and pace != 'calm':
        busy = [c for c in body[:-1] if c['beats'] >= 3 and c['scores']['motion'] > 0.5
                and c['beats'] * beat * RAMP_AVERAGE <= c['hi_t'] - c['lo_t']]
        for c in sorted(busy, key=lambda c: (-c['scores']['motion'] - c['density'], c['pos']))[:2]:
            c['ramp_hit'] = True

    flash = bool(hook) and any((c['file_index'], c['start']) < (hook['file_index'], hook['start']) for c in body)
    order = ([hook] if hook else []) + body
    for c in order:
        _place(c, c['beats'] * beat * (RAMP_AVERAGE if c.get('ramp_hit') else 1.0))

    def unit(c, chosen_, role=None):
        act = ACTS[c['act']][0]
        a, b = round(c['start'], 3), round(c['end'], 3)
        reasons = [f'{act} act ({bounds[c["act"]][1]:.0f}-{bounds[c["act"]][2]:.0f} s of the story)']
        if role == 'hook':
            reasons.append('hook: clearest subject with motion in the middle acts'
                           + ('; flash-forward, shown before earlier moments' if flash else ''))
        if chosen_:
            reasons.append(f'{c["beats"]} beats at {spec["bpm"]} BPM')
        reasons.append(f'subject fills {c["density"]:.0%} of the best crop (colour/motion estimate)')
        if c['scores']['motion'] > 0.6:
            reasons.append('high picture motion')
        if c.get('ramp_hit'):
            reasons.append('speed ramp: one of the busiest shots')
        if chosen_:
            why = None
        elif c['density'] < BACKGROUND:
            why = 'mostly background'
        else:
            why = 'lower score in its act, or not needed for the duration'
        return {'kind': 'shot', 'act': act, 'start': a, 'end': b, 'ranges': [[a, b]], 'text': '', 'words': [],
                'complete': False, 'file': c['file'], 'file_index': c['file_index'], 'scores': c['scores'],
                'score': c['score'], 'hook_score': 0.0, 'reasons': reasons, 'ramp': False, 'focus': c['focus'],
                'beats': c.get('beats'), 'ramp_hit': bool(c.get('ramp_hit')), 'scene_limits': [c['lo_t'], c['hi_t']],
                'status': 'chosen' if chosen_ else 'rejected', 'role': role,
                **({} if chosen_ else {'reject_reason': why})}
    units = [unit(c, True, 'hook' if c is hook else 'body') for c in order]
    unused = [unit(c, False) for c in pool if c not in chosen]
    report = {
        'pace': pace, 'bpm': spec['bpm'], 'beat_seconds': round(beat, 4),
        'shot_seconds': [round(spec['min'] * beat, 2), round(spec['max'] * beat, 2)],
        'acts': [{'name': n, 'from': round(a, 1), 'to': round(b, 1),
                  'shots': sum(1 for u in units if u['act'] == n and u['role'] == 'body')} for n, a, b in bounds],
        'hook': None if not hook else {'source': [units[0]['start'], units[0]['end']], 'file': hook['file'],
                                       'act': ACTS[hook['act']][0], 'flash_forward': flash},
        'background_moments_skipped': background,
        'excluded': excluded,
    }
    if flash:
        limitations.append('The first shot is a flash-forward from later in the source (hook); the rest is chronological.')
    total = sum(c['beats'] for c in order) * beat
    if total < target - 1:
        limitations.append(f'Only {total:.1f} s of usable material fits; target was {target:.0f} s.')
    return units, unused, report


def place_titles(lines, clips):
    """[(line, start, duration)]. ``clips`` is [(start, end, act)] in play order.

    Four lines follow the four acts; otherwise lines are spread over the cut evenly. A line starts on a cut.
    """
    total = clips[-1][1]
    starts = [a for a, _, _ in clips]
    marks = None
    if len(lines) == len(ACTS):
        first = {}
        for a, _, act in clips[1:] if len(clips) > 1 else clips:
            first.setdefault(act, a)
        if all(n in first for n, _ in ACTS):
            marks = [0.0] + [first[n] for n, _ in ACTS[1:]]
    if marks is None:
        marks = [0.0]
        for i in range(1, len(lines)):
            free = [s for s in starts if s > marks[-1] + 0.8]
            if not free:
                break
            marks.append(min(free, key=lambda s: abs(s - total * i / len(lines))))
    out = []
    for i, (line, a) in enumerate(zip(lines, marks)):
        end = marks[i + 1] if i + 1 < len(marks) else total
        length = min(end - a - 0.1, max(3.0, min(5.0, 1.5 + len(line) / 12)))
        out.append((line, round(a, 3), round(max(0.5, length), 3)))
    return out
