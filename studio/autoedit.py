"""Deterministic raw-footage -> timeline assembly.

Everything here is a heuristic over measured signals (analysis.py) and, when available, a
word-timed transcript. It does not understand content. Every edit goes through
``timeline.apply_op`` with ``origin: stage`` and the chosen/rejected moments are written to
``projects/<job>/decisions.json``.

Footage with little or no speech is planned as a story instead (see ``story.py``): acts by source
position, chronological, at most one flash-forward hook, optional title lines from the brief.

Ordering rule (meaning preservation): only ONE unit, the hook, may be moved to the front; all
other units stay in original order (file order, then source time). A sentence is never hoisted if
it opens with a connector ("but", "so", ...) or if the following sentence opens with one, and a
sentence opening with a connector is only used together with the sentence before it. Sentences are
never cut mid-word.
"""
from __future__ import annotations

import json
import os
import re
import statistics
import time
from pathlib import Path

from . import analysis
from . import engine as e
from . import reframe
from . import story
from . import timeline

PAD = 0.08
MERGE_GAP = 0.25
CUT_GAP = 0.35
UNPUNCTUATED_GAP = 0.6
MAX_UNPUNCTUATED = 15.0
MAX_WORDS = 7
MAX_CHARS = 32
SPEECH_TRANSITION_MAX = 2 * PAD - 0.01     # a crossfade may only overlap the cut padding

FILLERS = {'um', 'umm', 'uh', 'uhh', 'uhm', 'erm', 'er', 'hmm', 'hm', 'mm', 'mmm', 'ee', 'eee', 'eh',
           'э', 'ээ', 'эээ', 'эм', 'эмм', 'мм', 'ммм', 'хм', "ya'ni", 'yaʼni', 'yaʻni', 'yani'}
# Pure hesitation sounds, safe to cut in the middle of a sentence. FILLERS that are also real words ("ya'ni") or
# word parts are only dropped when they stand alone between pauses.
HESITATIONS = {'um', 'umm', 'uh', 'uhh', 'uhm', 'erm', 'hmm', 'mmm', 'eee', 'э', 'ээ', 'эээ', 'эм', 'эмм', 'ммм'}
NOISY_SNR = 30.0        # dB between speech and the noise floor under which the speech bus is denoised
CONNECTORS = {'and', 'but', 'so', 'because', 'then', 'also', 'or', 'however', 'lekin', 'ammo', 'va',
              'chunki', 'keyin', 'biroq', 'но', 'и', 'а', 'или', 'потому', 'поэтому', 'затем', 'однако'}
# Replies that make a flat first word: "Yeah, definitely.", "Okay, so ..."
REPLIES = {'yeah', 'yes', 'yep', 'ok', 'okay', 'well', 'right', 'sure', 'hello', 'hi', 'hey', 'thanks', 'ha', "xo'sh", 'mayli',
           'да', 'ну', 'так', 'окей', 'ладно', 'привет'}
REFERENTIAL = {'this', 'that', 'it', 'these', 'those', 'he', 'she', 'they', 'bu', 'shu', 'u', 'ular',
               'это', 'этот', 'он', 'она', 'они'}
QUESTION_WORDS = {'how', 'why', 'what', 'who', 'when', 'did', 'nega', 'qanday', 'nima', 'qachon', 'kim',
                  'как', 'почему', 'что', 'зачем', 'когда', 'кто'}
FIRST_PERSON = {'i', "i'm", "i've", 'we', 'my', 'our', 'men', 'biz', 'mening', 'я', 'мы', 'мой', 'наш'}
STRONG = {'never', 'always', 'best', 'worst', 'stop', 'mistake', 'secret', 'truth', 'hech', 'eng', 'doim',
          'xato', 'sir', 'никогда', 'всегда', 'самый', 'лучший', 'ошибка', 'секрет'}
NUMBER_WORDS = {'one', 'two', 'three', 'four', 'five', 'ten', 'hundred', 'thousand', 'bir', 'ikki', 'uch',
                "to'rt", 'besh', "o'n", 'один', 'два', 'три', 'четыре', 'пять', 'десять'}
STOPWORDS = {'the', 'and', 'for', 'this', 'that', 'with', 'from', 'your', 'you', 'are', 'was', 'have', 'make',
             'video', 'reel', 'reels', 'instagram', 'tiktok', 'youtube', 'shorts', 'assemble', 'edit', 'please',
             'post', 'clip', 'clips', 'footage', 'about', 'uchun', 'bilan', 'montaj', 'qil', 'mosla', 'hook',
             'что', 'это', 'для', 'как', 'сделай', 'видео', 'монтаж'}

# (style, word-start keywords). First style with the highest weighted hit count wins.
STYLE_KEYWORDS = (
    ('recipe-quick', ('recipe', 'cook', 'ingredient', 'retsept', 'taom', 'ovqat', 'pishir', 'рецепт', 'готов', 'блюд')),
    ('saas-demo', ('saas', 'software', 'dashboard', 'dastur', 'ilova', 'platforma', 'приложен', 'программ', 'сервис', 'app')),
    ('minimal-product', ('product', 'mahsulot', 'товар', 'продукт', 'unboxing', 'collection')),
    ('podcast-highlights', ('podcast', 'interview', 'episode', 'guest', 'suhbat', 'подкаст', 'интервью', 'выпуск')),
    ('tutorial-steps', ('tutorial', 'step', 'lesson', 'learn', 'guide', 'dars', "o'rgan", 'урок', 'научи', 'инструкц')),
    ('travel-story', ('travel', 'trip', 'sayohat', 'путешеств', 'поездк')),
    ('fitness-technique', ('fitness', 'workout', 'exercise', 'mashq', 'sport', 'тренировк', 'упражнен')),
)


# --------------------------------------------------------------------------- text helpers

def _norm(word):
    return re.sub(r"^[^\w']+|[^\w']+$", '', str(word).lower().replace('’', "'").replace('‘', "'"))


def _tokens(text):
    return [t for t in (_norm(w) for w in str(text).split()) if t]


def _keywords(brief):
    return {t for t in _tokens(brief) if len(t) >= 3 and t not in STOPWORDS}


def _complete(text):
    return str(text).rstrip(' "”»\')').endswith(('.', '?', '!', '…'))


# --------------------------------------------------------------------------- units

def _words(transcript, duration):
    out = []
    for seg_index, seg in enumerate((transcript or {}).get('segments') or []):
        for w in seg.get('words') or []:
            text = ' '.join(str(w.get('word', '')).split())
            a = max(0.0, float(w['start']))
            b = min(duration, float(w['end']))
            if text and b >= a and a < duration:
                out.append({'start': a, 'end': b, 'word': text[:60], 'segment': seg_index})
    out.sort(key=lambda w: w['start'])
    return out


def _sentences(words, limit):
    """Group words into sentence/phrase units. Never splits a word."""
    groups, cur = [], []
    for w in words:
        if cur:
            prev = cur[-1]
            gap = w['start'] - prev['end']
            ended = _complete(prev['word'])
            new_segment = w['segment'] != prev['segment']
            if ended or gap > UNPUNCTUATED_GAP or (new_segment and gap >= MERGE_GAP):
                groups.append(cur)
                cur = []
        cur.append(w)
    if cur:
        groups.append(cur)
    out = []
    stack = list(reversed(groups))
    while stack:
        g = stack.pop()
        span = g[-1]['end'] - g[0]['start']
        punctuated = any(_complete(w['word']) for w in g)
        if span > limit and not punctuated and len(g) > 3:
            k = max(range(1, len(g)), key=lambda i: g[i]['start'] - g[i - 1]['end'])
            stack += [g[k:], g[:k]]
            continue
        out.append(g)
    return out


def _speech_ranges(group, all_words, duration):
    """Kept source ranges of one sentence: split at pauses > CUT_GAP and around hesitation sounds, padded without
    touching neighbours."""
    runs = [[group[0]]]
    for w in group[1:]:
        prev = runs[-1][-1]
        if w['start'] - prev['end'] > CUT_GAP or (_norm(w['word']) in HESITATIONS) != (_norm(prev['word']) in HESITATIONS):
            runs.append([w])
        else:
            runs[-1].append(w)
    index = {id(w): i for i, w in enumerate(all_words)}
    ranges, kept = [], []
    for run in runs:
        if all(_norm(w['word']) in FILLERS for w in run):
            continue
        i, j = index[id(run[0])], index[id(run[-1])]
        lo = max(0.0, run[0]['start'] - PAD, all_words[i - 1]['end'] if i else 0.0)
        hi = min(duration, run[-1]['end'] + PAD, all_words[j + 1]['start'] if j + 1 < len(all_words) else duration)
        lo, hi = min(lo, run[0]['start']), max(hi, run[-1]['end'])
        if hi - lo < 0.1:
            hi = min(duration, lo + 0.1)
        ranges.append([round(lo, 3), round(hi, 3)])
        kept += run
    return ranges, kept


def _subtract(span, holes):
    out = [list(span)]
    for ha, hb in holes:
        nxt = []
        for a, b in out:
            if hb <= a or ha >= b:
                nxt.append([a, b])
                continue
            if ha > a:
                nxt.append([a, ha])
            if hb < b:
                nxt.append([hb, b])
        out = nxt
    return out


def _window(values, a, b, step=0.5):
    if not values:
        return []
    i = min(len(values) - 1, int(a / step))
    j = max(i + 1, min(len(values), int(b / step + 0.999)))
    return values[i:j]


def speech_noise(info, words):
    """dB between the level while somebody speaks and the level in the pauses, or None when unmeasurable."""
    energy = info['energy']
    if not words or len(energy) < 8:
        return None
    speaking = {i for w in words for i in range(int(w['start'] * 2), int(w['end'] * 2) + 1)}
    talk = [v for i, v in enumerate(energy) if i in speaking]
    rest = [v for i, v in enumerate(energy) if i not in speaking and v > -89]
    if len(talk) < 4 or len(rest) < 2:
        return None
    return round(statistics.median(talk) - statistics.median(rest), 1)


def _mean(values, default=0.0):
    return sum(values) / len(values) if values else default


def _visual_units(info, pace, has_speech_knowledge):
    """Scene-bounded shots (no transcript words). Returns (units, notes)."""
    duration = info['duration']
    notes = []
    bounds = [0.0, *info['scenes'], duration]
    spans = [[a, b] for a, b in zip(bounds[:-1], bounds[1:]) if b - a >= 0.8]
    audio_cuts = bool(info['audio'] and info['silences'] and not has_speech_knowledge)
    holes = [*info['black'], *info.get('frozen', [])]
    if audio_cuts:
        holes += info['silences']
    pieces = [p for s in spans for p in _subtract(s, holes) if p[1] - p[0] >= 0.8]
    if not pieces:
        pieces = [p for s in spans for p in _subtract(s, info['black']) if p[1] - p[0] >= 0.8] or [[0.0, duration]]
        notes.append(f'{info["name"]}: every span looked black, frozen or silent; used it anyway')
    size = min(12.0, max(1.5, float(pace)))
    units = []
    for a, b in pieces:
        limit = 12.0 if audio_cuts else size
        t = a
        while b - t >= 0.8:
            end = b if b - t <= limit * 1.4 else t + limit
            units.append({'start': round(t, 3), 'end': round(end, 3), 'ranges': [[round(t, 3), round(end, 3)]],
                          'words': [], 'text': '', 'complete': False,
                          'kind': 'audio-activity' if audio_cuts else 'shot'})
            t = end
    return units, notes


# --------------------------------------------------------------------------- scoring

def _unit_duration(u):
    return sum(b - a for a, b in u['ranges']) / (1.3 if u.get('ramp') else 1.0)


def _score(u, info, med_db, p90_motion, keywords):
    scores, reasons = {}, []
    a, b = u['start'], u['end']
    length = max(0.1, sum(y - x for x, y in u['ranges']))
    db = _mean([x for r in u['ranges'] for x in _window(info['energy'], *r)], None)
    if db is not None and med_db is not None:
        scores['loudness'] = round(0.5 * max(0.0, min(1.0, (db - med_db) / 12 + 0.5)), 3)
        if db > med_db + 1:
            reasons.append('louder than the file median')
    motion = min(1.0, _mean(_window(info['motion'], a, b)) / p90_motion) if p90_motion > 0 else 0.0
    scores['motion'] = round((0.4 if u['words'] else 1.5) * motion, 3)
    if motion > 0.6:
        reasons.append('high picture motion')
    scores['position'] = round(0.2 * (1 - a / info['duration']), 3)
    if u['words']:
        density = len(u['words']) / length
        scores['speech_density'] = round(min(1.0, density / 3.0), 3)
        if density >= 2:
            reasons.append(f'dense speech ({density:.1f} words/s)')
    else:
        sharp = _window(info['sharpness'], a, b)
        top = max(info['sharpness'] or [0]) or 1
        scores['sharpness'] = round(0.4 * _mean(sharp) / top, 3)
    if keywords and u['text']:
        toks = _tokens(u['text'])
        hits = sorted(k for k in keywords if any(t.startswith(k) for t in toks))
        if hits:
            scores['keywords'] = round(1.5 * min(1.0, len(hits) / 2), 3)
            reasons.append('matches brief: ' + ', '.join(hits[:5]))
    return scores, reasons


def _hook_score(u):
    """Positive only for speech; higher means a better opening line."""
    if not u['words']:
        return 0.0, []
    toks = _tokens(u['text'])
    s, why = 0.0, []
    if u['text'].rstrip().endswith('?'):
        s += 1.0
        why.append('question')
    if toks and toks[0] in QUESTION_WORDS or any(t in ('nega', 'qanday', 'как', 'почему', 'how', 'why') for t in toks):
        s += 0.8
        why.append('how/why wording')
    if any(c.isdigit() for c in u['text']) or set(toks) & NUMBER_WORDS:
        s += 0.6
        why.append('contains a number')
    if set(toks) & FIRST_PERSON and set(toks) & STRONG:
        s += 0.8
        why.append('strong first-person statement')
    elif set(toks) & STRONG:
        s += 0.4
        why.append('strong wording')
    if u['complete']:
        s += 0.5
        why.append('complete sentence')
    d = _unit_duration(u)
    if d <= 4:
        s += 0.5
        why.append('short (<= 4 s)')
    elif d > 8:
        s -= 0.8
    if toks and toks[0] in REFERENTIAL:
        s -= 0.7
        why.append('opens with a reference word (penalised)')
    if toks and toks[0] in REPLIES:
        s -= 1.5
        why.append('opens with a reply word (penalised)')
    return round(s, 3), why


def _connector(u):
    toks = _tokens(u['text'])
    return bool(toks) and toks[0] in CONNECTORS


# --------------------------------------------------------------------------- selection

def _select(units, target, limitations):
    """Choose units and their play order. Marks status/role on every unit."""
    limit = target + 1.0
    usable = [u for u in units if u['status'] != 'rejected']
    if not usable:
        raise ValueError('No usable moments found in the supplied footage')
    by_key = {(u['file_index'], u['seq']): u for u in usable}

    def neighbour(u, step):
        return by_key.get((u['file_index'], u['seq'] + step))

    def hookable(u):
        nxt = neighbour(u, 1)
        return (u['words'] and u['complete'] and not _connector(u) and not (nxt and nxt['words'] and _connector(nxt))
                and _unit_duration(u) <= min(8.0, limit))
    hooks = [u for u in usable if hookable(u) and u['hook_score'] > 0]
    if hooks:
        hook = max(hooks, key=lambda u: (u['hook_score'], u['score'], -u['start']))
    else:
        fitting = [u for u in usable if _unit_duration(u) <= limit and not _connector(u)]
        visual = [u for u in fitting if not u['words']]
        hook = None
        if visual and len(visual) == len(fitting):
            hook = max(visual, key=lambda u: u['score'])
        elif any(u['words'] for u in usable):
            limitations.append('No sentence qualified as a hook; kept the original order.')

    chosen = [hook] if hook else []
    total = _unit_duration(hook) if hook else 0.0
    if hook and hook['text'].rstrip().endswith('?'):      # a question that opens the video must be answered in it
        answer = neighbour(hook, 1)
        while answer and answer['words'] and answer['text'].rstrip().endswith('?'):
            answer = neighbour(answer, 1)
        if answer and answer['words'] and total + _unit_duration(answer) <= limit:
            answer['reasons'].append('answers the opening question')
            chosen.append(answer)
            total += _unit_duration(answer)
    for u in sorted(usable, key=lambda u: (-u['score'], u['file_index'], u['start'])):
        if total >= target * 0.95:
            break
        if u in chosen:
            continue
        group = [u]
        head = u
        while head['words'] and _connector(head):
            prev = neighbour(head, -1)
            if prev is None:            # first sentence of its file: no context to lose
                break
            if hook is not None and prev is hook:
                group = []
                break
            if prev in chosen:
                break
            group.insert(0, prev)
            head = prev
        need = sum(_unit_duration(g) for g in group)
        if group and total + need <= limit:
            chosen += group
            total += need

    # Fill a remaining hole by shortening one visual shot (never speech).
    if total < target * 0.9:
        for u in sorted(usable, key=lambda u: -u['score']):
            room = target - total
            if u not in chosen and u['kind'] == 'shot' and room >= 0.8:
                a, b = u['ranges'][0]
                u['ranges'] = [[a, round(min(b, a + room), 3)]]
                u['end'], u['ramp'] = u['ranges'][0][1], False
                chosen.append(u)
                total += _unit_duration(u)

    if not chosen:
        best = max(usable, key=lambda u: (u['score'], -u['start']))
        kept, room = [], target
        for a, b in best['ranges']:
            if room < 0.2:
                break
            if b - a > room:
                ends = [w['end'] for w in best['words'] if a < w['end'] <= a + room]
                b = (max(ends) if ends else a + (0 if best['words'] else room))
                if b - a >= 0.1:
                    kept.append([a, round(b, 3)])
                break
            kept.append([a, b])
            room -= b - a
        if not kept:
            raise ValueError('No moment fits the target duration without cutting a word')
        best['ranges'] = kept
        best['words'] = [w for w in best['words'] if any(a - 0.01 <= w['start'] and w['end'] <= b + 0.01 for a, b in kept)]
        limitations.append('Every sentence is longer than the target; the best one was shortened at a word boundary.')
        chosen, total = [best], _unit_duration(best)

    if total < target * 0.9:
        limitations.append(f'Only {total:.1f} s of usable material fits; target was {target:.0f} s.')
    rest = sorted((u for u in chosen if u is not hook), key=lambda u: (u['file_index'], u['start']))
    order = ([hook] if hook and hook in chosen else []) + rest
    for u in usable:
        if u in order:
            u['status'], u['role'] = 'chosen', 'hook' if u is hook else 'body'
        else:
            u['status'], u['reject_reason'] = 'rejected', 'lower score or did not fit the target duration'
    return order


# --------------------------------------------------------------------------- style

def _auto_style(brief, transcripts, infos):
    speech = sum(len(_words(t, infos[f]['duration'])) for f, t in transcripts.items() if f in infos)
    brief_toks = _tokens(brief)
    text_toks = [tok for t in transcripts.values() for s in (t or {}).get('segments') or [] for tok in _tokens(s.get('text', ''))]
    best, best_score, hit_words = None, 0, []
    for style, keys in STYLE_KEYWORDS:
        def match(tok):
            return any(tok == k if len(k) <= 3 else tok.startswith(k) for k in keys)
        b = [t for t in brief_toks if match(t)]
        t = [t for t in text_toks if match(t)]
        score = 3 * len(b) + (len(t) if len(t) >= 2 else 0)
        if score > best_score and style in e.STYLES:
            best, best_score, hit_words = style, score, sorted(set(b + t))[:4]
    if best:
        return best, 'keyword heuristic matched: ' + ', '.join(hit_words)
    if speech >= 10:
        return 'talking-head', f'heuristic default for speech footage ({speech} transcribed words)'
    motion = _mean([m for i in infos.values() for m in i['motion']])
    if not any(i['audio'] for i in infos.values()) or transcripts:
        if motion > 0.04:
            return 'fast-cut-reel', f'no speech found and high motion ({motion:.3f}); heuristic'
        return 'vlog-montage', f'no speech found and low motion ({motion:.3f}); heuristic'
    return 'talking-head', 'heuristic default; no transcript available'


def _style_defaults(style):
    out = {'effects': ['none', 'zoom-in'], 'transition': 'cut', 'transition_duration': 0.0,
           'caption_preset': 'clean', 'text_preset': 'title', 'pace': e.STYLES[style].pace}
    try:
        from .presets import STYLE_PRESETS
        preset = STYLE_PRESETS[style]
    except (ImportError, KeyError):
        return out
    for k in out:
        if preset.get(k) is not None:
            out[k] = preset[k]
    return out


# --------------------------------------------------------------------------- captions

def _greedy(words, chars):
    out, cur = [], []
    for w in words:
        if cur and (len(cur) >= MAX_WORDS or len(' '.join(x['word'] for x in [*cur, w])) > chars):
            out.append(cur)
            cur = []
        cur.append(w)
    return out + [cur] if cur else out


def _chunks(words):
    """Caption-sized groups, broken at sentence ends, with even line lengths (no orphan last word)."""
    sentence = []
    for i, w in enumerate(words):
        sentence.append(w)
        if _complete(w['word']) or i == len(words) - 1:
            best = _greedy(sentence, MAX_CHARS)
            for chars in range(MAX_CHARS - 1, 7, -1):
                tighter = _greedy(sentence, chars)
                if len(tighter) > len(best) and len(best):
                    break
                best = tighter
            yield from best
            sentence = []


def build_captions(tl, clip_words):
    """Captions in NEW timeline time.

    ``clip_words`` maps V1 item id -> source-time words inside that item. A word at source time s
    lands at ``layout_start(item) + (s - item.in) / speed``; ``video_layout`` already subtracts
    transition overlaps.
    """
    layout = timeline.video_layout(tl)
    caps, last_end = [], 0.0
    for item, (start, end) in zip(tl['tracks']['video'], layout):
        speed = item.get('speed', 1.0)

        def at(s):
            return min(end, max(start, start + (s - item['in']) / speed))
        for chunk in _chunks(clip_words.get(item['id'], [])):
            a = round(max(at(chunk[0]['start']), last_end), 3)
            b = round(max(a + 0.1, at(chunk[-1]['end'])), 3)
            words = []
            for w in chunk:
                wa = round(min(b, max(a, at(w['start']))), 3)
                wb = round(min(b, max(wa, at(w['end']))), 3)
                words.append({'start': wa, 'end': wb, 'word': w['word']})
            caps.append({'start': a, 'end': b, 'text': ' '.join(w['word'] for w in chunk)[:200], 'words': words})
            last_end = b
    return caps


# --------------------------------------------------------------------------- story mode

def _story_motion(clips, pace, apply, report, registry_effects):
    """Punch zooms, speed ramps and act-change flashes for story shots. Returns (tl, act cuts, ramps)."""
    tl, act_cuts, ramps, previous, choices = None, [], 0, None, []
    for n, (item_id, u, (a, b)) in enumerate(clips):
        notes = []
        seconds = b - a
        if u['ramp_hit']:
            tl, _ = apply('motion', {'op': 'set_speed', 'id': item_id, 'from': 1.8, 'to': 0.8})
            ramps += 1
            seconds /= story.RAMP_AVERAGE
            notes.append('speed ramp 1.8x to 0.8x (one of the busiest shots)')
        new_act = u['role'] == 'body' and previous is not None and u['act'] != previous
        effect = 'none'
        if new_act:
            act_cuts.append(item_id)
            if pace != 'calm':
                effect = 'whip-blur-in' if u['act'] == 'climax' else 'flash-hit'
                notes.append(f'{effect}: start of the {u["act"]} act')
        elif not u['ramp_hit']:
            if u['role'] == 'hook' and pace != 'calm':
                effect = 'punch-in'
                notes.append('quick 1.12 punch on the hook')
            elif n % 2:
                if pace != 'calm' and u['act'] == 'climax':
                    effect = 'punch-in'
                    notes.append('quick 1.12 punch on an alternate climax shot')
                else:
                    end = 1.05 if pace == 'calm' else 1.08
                    tl, _ = apply('motion', {'op': 'set_keyframes', 'id': item_id, 'prop': 'scale', 'keys': [
                        {'t': 0, 'v': 1.0, 'ease': 'linear'}, {'t': round(seconds, 3), 'v': end, 'ease': 'linear'}]})
                    notes.append(f'slow push 1.00 to {end:.2f} on an alternate shot')
        if effect != 'none' and effect in registry_effects:
            tl, _ = apply('motion', {'op': 'set_effect', 'id': item_id, 'effect': effect})
        if u['role'] == 'body':
            previous = u['act']
        u['reasons'] += notes
        choices.append({'item': item_id, 'motion': notes or ['held: alternate shots stay still']})
    report['motion'] = choices
    return tl, act_cuts, ramps


def _story_sound(pace, act_cuts, titles, apply):
    """Synthesized bed, hits, whooshes and riser. Returns the choice and why."""
    calm = pace == 'calm'
    final = titles[-1]['start'] if len(titles) > 1 else None
    design = {'bpm': story.PACES[pace]['bpm'], 'bed': True, 'hits': not calm, 'level': 0.6 if calm else 1.0,
              'duck_db': 8, 'crossfade': 0.06 if calm else 0.04, 'whoosh': act_cuts,
              'riser': None if calm else final}
    apply('audio', {'op': 'set_project', 'sound': design})
    return {**design, 'reason': 'synthesized bed on the cut grid (replaced by user music when some is added), source '
                                'audio 8 dB lower with short fades at every cut'
                                + ('; calm pace: no hits or riser' if calm else
                                   ', a hit on every cut, a whoosh into each new act, a riser into the final title')}


def _story_titles(brief, tl, clips, preset, registry_text, apply, limitations, position, kinetic=False):
    """Put the brief's title lines (or a short first-sentence hook) on the timeline. Never writes copy."""
    lines = story.title_lines(brief)
    source = 'title lines from the brief'
    if not lines:
        m = re.search(r'(?i)\bhook\s*[:=]\s*([^\n]+)', brief or '')
        hook = m.group(1).strip().strip('"“”«»') if m else ''
        if hook and len(hook) <= 40:
            lines, source = [hook], '"hook:" in the brief'
        else:
            hook, why = story.brief_hook(brief)
            if not hook:
                limitations.append(f'No on-screen text added: {why}.')
                return []
            lines, source = [hook], why
    clean, removed = [], ''
    for line in lines:
        line, gone = story.drawable_text(line)
        removed += gone
        if line:
            clean.append(line)
    if removed:
        limitations.append(f'Removed symbols no installed font can draw: {" ".join(removed)}')
    if not clean:
        return []
    layout = timeline.video_layout(tl)
    placed = story.place_titles(clean, [(a, b, u['act']) for (a, b), (_, u, _) in zip(layout, clips)])
    if len(placed) < len(clean):
        limitations.append(f'Only {len(placed)} of {len(clean)} title lines fit the cut.')
    choice = preset['text_preset'] if preset['text_preset'] in story.TITLE_PRESETS else 'title-pop'
    if kinetic:
        choice = 'kinetic-slam'
    if choice not in registry_text:
        choice = 'title'
    out = []
    for line, start, length in placed:
        _, ev = apply('scriptwriter', {'op': 'add_text', 'text': line, 'start': start, 'duration': length,
                                       'preset': choice, 'position': position})
        out.append({'item': ev['target'], 'text': line, 'start': start, 'duration': length, 'source': source})
    apply('scriptwriter', {'op': 'set_meta', 'hook': placed[0][0][:160]})
    return out


def _supplied_media(music, images, total, apply, speech):
    """Lay the operator's own music under the whole cut and show their images as small overlays."""
    out = []
    at = 0.0
    while music and total - at > 0.5 and len(out) < timeline.MAX_ITEMS['audio']:
        name = music[len(out) % len(music)]                 # several tracks play in turn; a short one repeats
        length = min(timeline.media_info(name, ('audio',))['duration'], total - at)
        length = int(length * 1000) / 1000
        if length < 0.5:
            break
        last = total - at - length < 0.5
        _, ev = apply('audio', {'op': 'add_audio', 'file': name, 'in': 0, 'out': length, 'start': round(at, 3),
                                'volume': 0.25 if speech else 0.6, 'role': 'music', 'fade_in': 0.3 if not out else 0,
                                'fade_out': min(1.5, length / 2) if last else 0})
        out.append({'item': ev['target'], 'file': name, 'use': 'music', 'at': round(at, 3)})
        at += length
    room = total - 2.0                                      # keep the hook clean
    for n, name in enumerate(images[:max(0, int(room // 3.5))]):
        start = round(2.0 + n * room / len(images[:max(1, int(room // 3.5))]), 3)
        _, ev = apply('visual', {'op': 'add_overlay', 'file': name, 'out': 3, 'start': start, 'layout': 'pip-tr'})
        out.append({'item': ev['target'], 'file': name, 'use': 'image', 'at': start})
    return out


# --------------------------------------------------------------------------- assemble

def assemble(job, files, brief='', style='auto', fmt='9:16', target=30, language='auto', actor=None,
             transcripts=None, progress=None, *, pace=0.0, allow_model_download=False, cut_pace=None) -> dict:
    """Build a timeline for ``job`` from raw footage and return the decision report.

    ``transcripts``: {file: transcript} in the ``analysis.transcribe`` shape; None means transcribe
    here when faster-whisper is available; ``{}`` forces visual/energy-only mode.
    ``actor``: only its ``agent_id`` is used; origin is always ``stage``.
    ``pace``: seconds to sleep after each op so a UI can show edits one by one (0 = none).
    ``cut_pace``: 'calm', 'balanced' or 'fast' shot lengths for story mode; default from the style.
    """
    if not files:
        raise ValueError('No input files')
    files = list(dict.fromkeys(files))
    music = [f for f in files if Path(f).suffix.lower() in timeline.AUDIO_EXT]
    images = [f for f in files if Path(f).suffix.lower() in timeline.IMAGE_EXT]
    files = [f for f in files if f not in music and f not in images]
    if not files:
        raise ValueError('Add at least one video')
    target = float(target)
    if not 1 <= target <= timeline.MAX_DURATION:
        raise ValueError(f'Duration must be 1-{timeline.MAX_DURATION:.0f} seconds')
    if fmt not in timeline.FORMATS:
        raise ValueError('Unknown format')
    if style != 'auto' and style not in e.STYLES:
        raise ValueError('Unknown style')

    def step(f, label):
        if progress:
            progress(f, label)

    limitations = [
        'Selection is heuristic (measured audio/motion signals and word lists), not semantic understanding.',
        'Smart reframing follows a saliency estimate (edges and motion), not face or subject detection.',
    ]
    step(0.0, 'analyze')
    infos = {f: analysis.analyze(f) for f in files}

    subtitle_reason = ''
    if transcripts is None:
        transcripts = {}
        for f in files:
            if not infos[f]['audio']:
                continue
            try:
                transcripts[f] = analysis.transcribe(f, None if language == 'auto' else language,
                                                     allow_download=allow_model_download)
            except analysis.TranscriptionUnavailable as ex:
                subtitle_reason = str(ex)
                break
    words = {f: _words(transcripts.get(f), infos[f]['duration']) for f in files}
    speech_ratio = {f: sum(w['end'] - w['start'] for w in words[f]) / infos[f]['duration'] for f in files}
    speaking = [f for f in files if len(words[f]) >= 3 and speech_ratio[f] >= 0.1]
    has_words = any(words.values())
    is_story = not speaking
    if not has_words:
        subtitle_reason = subtitle_reason or ('no transcript with words was available' if any(i['audio'] for i in infos.values())
                                              else 'the footage has no audio')
        limitations.append(f'Subtitles unavailable: {subtitle_reason}. Cuts rely on picture and audio level only.')
    else:
        limitations.append('Subtitle text and word timing come from speech recognition; proofread before publishing.')

    if style == 'auto':
        style, style_reason = _auto_style(brief, transcripts, infos)
        auto = True
    else:
        style_reason, auto = 'selected by the operator', False
    preset = _style_defaults(style)

    # B-roll sources: files with little or no speech, only when we actually know there is speech elsewhere.
    broll_files = []
    if speaking:
        broll_files = [f for f in files if f not in speaking and (f in transcripts or not infos[f]['audio'])
                       and speech_ratio[f] < 0.1]
    elif has_words:
        speaking = [f for f in files if words[f]]

    step(0.4, 'plan')
    keywords = _keywords(brief)
    units, broll_shots = [], []
    story_report, story_order, story_unused = None, [], []
    if is_story:
        story_pace = story.cut_pace(cut_pace, preset['pace'])
        crop_w, crop_h = timeline.FORMATS[fmt]
        fractions = {f: min(1.0, (crop_w / crop_h) / (infos[f]['width'] / infos[f]['height'])) for f in files}
        tracks = {f: reframe.track(f) for f in files}
        story_order, story_unused, story_report = story.plan(
            files, infos, target, story_pace, limitations, tracks, fractions,
            # No ramps unless every source is known to have no speech: silent, or transcribed and (almost) wordless.
            ramps=all(not infos[f]['audio'] or (f in transcripts and speech_ratio[f] < 0.02) for f in files))
        for u in story_order + story_unused:
            u['words'] = [w for w in words[u['file']] if u['start'] <= (w['start'] + w['end']) / 2 <= u['end']]
            if u['words']:
                # Shift (keeping the length, so the beat grid holds) before widening around a word.
                lo_t, hi_t = u['scene_limits']
                length = u['end'] - u['start']
                head, tail = u['words'][0]['start'] - 0.02, u['words'][-1]['end'] + 0.02
                a = max(lo_t, min(max(min(u['start'], head), tail - length), hi_t - length))
                u['start'], u['end'] = round(a, 3), round(a + length, 3)           # never cut inside a transcribed word
                u['start'] = round(min(u['start'], max(0.0, u['words'][0]['start'] - 0.02)), 3)
                u['end'] = round(max(u['end'], min(infos[u['file']]['duration'], u['words'][-1]['end'] + 0.02)), 3)
                u['ramp_hit'] = False
                u['text'] = ' '.join(w['word'] for w in u['words'])
            u['ranges'] = [[u['start'], u['end']]]
        units = story_order + story_unused
    for fi, f in enumerate([] if is_story else files):
        info = infos[f]
        med = statistics.median(info['energy']) if info['energy'] else None
        p90 = sorted(info['motion'])[int(0.9 * (len(info['motion']) - 1))] if info['motion'] else 0
        if words[f] and f not in broll_files:
            found = []
            for group in _sentences(words[f], min(MAX_UNPUNCTUATED, max(3.0, target))):
                text = ' '.join(w['word'] for w in group)
                ranges, kept = _speech_ranges(group, words[f], info['duration'])
                u = {'kind': 'speech', 'text': text, 'words': kept, 'complete': _complete(text), 'ranges': ranges,
                     'start': ranges[0][0] if ranges else round(group[0]['start'], 3),
                     'end': ranges[-1][1] if ranges else round(group[-1]['end'], 3)}
                if not ranges or all(_norm(w['word']) in FILLERS for w in group):
                    u.update(status='rejected', reject_reason='filler words only')
                found.append(u)
            # Whisper transcripts without any punctuation still count as phrase units.
            if not any(u['complete'] for u in found):
                for u in found:
                    u['complete'] = True
                limitations.append(f'{f}: transcript has no punctuation; pauses were used as sentence ends.')
        else:
            found, notes = _visual_units(info, preset['pace'], f in transcripts)
            limitations += notes
        seq = 0
        for u in found:
            u.update(file=f, file_index=fi)
            u.setdefault('status', 'candidate')
            if u['status'] != 'rejected':
                u['seq'] = seq
                seq += 1
            else:
                u['seq'] = -1
            # Ramps only where we know nobody is speaking.
            known_silent = not info['audio'] or f in transcripts
            u['ramp'] = u['kind'] == 'shot' and known_silent and u['end'] - u['start'] > 2.5
            u['scores'], u['reasons'] = _score(u, info, med, p90, keywords)
            u['score'] = round(sum(u['scores'].values()), 3)
            u['hook_score'], why = _hook_score(u)
            if why:
                u['reasons'].append('hook signals: ' + ', '.join(why))
            u['score'] = round(u['score'] + 0.6 * max(0.0, u['hook_score']), 3)
        (broll_shots if f in broll_files else units).extend(found)
    if not units:                      # nothing but B-roll candidates
        units, broll_shots = broll_shots, []
    for n, u in enumerate(units + broll_shots):
        u['id'] = f'u{n + 1:03}'
        u.setdefault('role', None)
        u['timeline_items'] = []
    if any(u['kind'] == 'audio-activity' for u in units):
        limitations.append('Without a transcript, cuts follow silences and scene changes; a word could still be clipped.')

    order = story_order if is_story else _select(units, target, limitations)
    if not is_story and order and order[0]['role'] == 'hook' and any(
            (u['file_index'], u['start']) < (order[0]['file_index'], order[0]['start']) for u in order[1:]):
        limitations.append('The hook sentence was moved to the front; check it still reads correctly out of order.')

    # ---------------------------------------------------------------- edits
    agent_id = (actor or {}).get('agent_id')

    def who(role):
        return {'origin': 'stage', 'agent': role, 'agent_id': agent_id or 'stage:' + role}

    def apply(role, op):
        tl_, ev = timeline.apply_op(job, {**op, '_origin': 'stage'}, who(role))
        if pace:
            time.sleep(float(pace))
        return tl_, ev

    lang = language
    if lang == 'auto':
        detected = [t.get('language') for f, t in transcripts.items() if words.get(f)]
        lang = detected[0] if detected and detected[0] in ('uz', 'en', 'ru') else 'auto'
    step(0.5, 'edit')
    tl = timeline.create(job, timeline.empty(job, fmt, style, lang), who('director'))
    registry_effects, registry_transitions, registry_text, registry_captions = timeline._registry()

    clips = []                                  # (item_id, unit, range)
    for u in order:
        for a, b in u['ranges']:
            if len(clips) >= timeline.MAX_ITEMS['video']:
                limitations.append('Clip limit reached; later moments were dropped.')
                break
            tl, ev = apply('editor', {'op': 'add_clip', 'file': u['file'], 'in': a, 'out': b})
            clips.append((ev['target'], u, (a, b)))
            u['timeline_items'].append(ev['target'])

    rotation = [x for x in preset['effects'] if x in registry_effects] or ['none']
    ramp_count = 0
    for n, (item_id, u, (a, b)) in enumerate(clips if not is_story else []):
        if u['ramp']:
            tl, _ = apply('motion', {'op': 'set_speed', 'id': item_id, 'from': 1.0, 'to': 1.6})
            ramp_count += 1
        effect = rotation[n % len(rotation)]
        if effect == 'freeze-hold-end' and u['kind'] != 'shot':
            effect = 'none'
        if effect != 'none':
            tl, _ = apply('motion', {'op': 'set_effect', 'id': item_id, 'effect': effect})
        kind = preset['transition']
        if n and kind != 'cut' and kind in registry_transitions and clips[n - 1][1] is not u:
            prev_u = clips[n - 1][1]
            lengths = [timeline.item_duration(tl['tracks']['video'][i]) for i in (n - 1, n)]
            d = min(float(preset['transition_duration']), lengths[0] / 2, lengths[1] / 2)
            if u['kind'] != 'shot' or prev_u['kind'] != 'shot':
                # A crossfade may only overlap the silent padding, never a word.
                prev_b, this_a = clips[n - 1][2][1], a
                tail = prev_b - max((w['end'] for w in prev_u['words'] if w['end'] <= prev_b + 0.01), default=prev_b - PAD)
                head = min((w['start'] for w in u['words'] if w['start'] >= this_a - 0.01), default=this_a + PAD) - this_a
                d = min(d, SPEECH_TRANSITION_MAX, tail + head)
            if d >= 0.1:
                tl, _ = apply('motion', {'op': 'set_transition', 'id': item_id, 'type': kind, 'duration': round(d, 3)})

    width, height = timeline.FORMATS[fmt]
    act_cuts = []                              # first shot of each new act (not the hook)
    if is_story:
        tl, act_cuts, ramp_count = _story_motion(clips, story_pace, apply, story_report, registry_effects)
        tl = timeline.load(job)
    whole = set()                              # files shown uncropped
    fitted = 0
    for n, (item_id, u, (a, b)) in enumerate(clips):
        info = infos[u['file']]
        if abs((info['width'] / info['height']) / (width / height) - 1) <= 0.02:
            continue
        mid = (a + b) / 2
        focus = u.get('focus') or next((s for s in info['focus'] if s['start'] <= mid < s['end']), None)
        fraction = (width / height) / (info['width'] / info['height'])
        if fraction < 1 and (is_story or u['kind'] == 'speech'):
            keys, path = reframe.crop_path(reframe.track(u['file']), a, b, fraction)
            if keys is None and not is_story:      # speech: hold a steady crop rather than lose the frame
                keys = [{'t': 0.0, 'x': 0.5}] if not focus else [{'t': 0.0, 'x': min(1.0, max(0.0, (focus['x'] - fraction / 2) / (1 - fraction)))}]
            if keys is None:
                tl, _ = apply('visual', {'op': 'set_reframe', 'id': item_id, 'fit': 'fit'})
                whole.add(u['file'])
                fitted += 1
                u['reasons'].append(f'shown whole: the subject moves further than a crop can follow '
                                    f'(lost {path["missed"]:.0%} of samples)')
            else:
                x = statistics.median(k['x'] for k in keys)
                op = {'op': 'set_reframe', 'id': item_id, 'x': round(x, 4), 'y': 0.5, 'fit': 'fill'}
                if len(keys) > 1:
                    op['path'] = keys
                tl, _ = apply('visual', op)
                u['reasons'].append('full-bleed crop, ' + ('held still on the subject' if len(keys) == 1 else
                                    f'following the subject ({len(keys)} path keys)'))
        elif focus:
            op = {'op': 'set_reframe', 'id': item_id, 'mode': 'auto', 'x': focus['x'], 'y': focus['y']}
            if is_story:
                op['fit'] = 'fill'
            tl, _ = apply('visual', op)
    if whole:
        limitations.append(f'{", ".join(sorted(whole))}: {fitted} shot(s) shown whole on a background, because a crop '
                           'could not follow the subject.')

    clip_words = {}
    for item_id, u, (a, b) in clips:
        clip_words[item_id] = [w for w in u['words'] if a - 0.01 <= (w['start'] + w['end']) / 2 <= b + 0.01]
    captions = build_captions(tl, clip_words)[:timeline.MAX_ITEMS['captions']]
    if captions:
        op = {'op': 'set_captions', 'items': captions}
        if preset['caption_preset'] in registry_captions:
            op['style'] = preset['caption_preset']
        tl, _ = apply('captions', op)

    # Hook title: an explicit "hook: ..." from the brief, else a whole opening clause actually spoken.
    hook_unit = next((u for u in order if u['role'] == 'hook'), None)
    title = ''
    titles = []
    if is_story and clips and not captions:
        titles = _story_titles(brief, tl, clips, preset, registry_text, apply, limitations,
                               'top' if clips and fitted == len(clips) else 'lower', story_pace != 'calm')
        tl = timeline.load(job)
        story_report['titles'] = titles
    if is_story:
        story_report['sound'] = _story_sound(story_pace, act_cuts, titles, apply)
        tl = timeline.load(job)
    m = None if titles or (is_story and not captions) else re.search(r'(?i)\bhook\s*[:=]\s*([^\n]+)', brief or '')
    if is_story and not captions:
        pass
    elif m:
        title = m.group(1).strip().strip('"“”«»')
    elif hook_unit and hook_unit['text']:
        sentence = hook_unit['text'].strip()
        clause = re.split(r'(?<=[,;:.?!…])\s', sentence)[0]
        for candidate in (sentence, clause):
            candidate = candidate.rstrip(' ,;:.')
            if len(candidate) <= 40:
                title = candidate
                break
    if title and len(title) <= 40 and clips:
        choice = preset['text_preset'] if preset['text_preset'] in ('title', 'title-pop', 'headline-slam', 'highlight-box', 'outline-big') else 'title-pop'
        if choice not in registry_text:
            choice = 'title'
        hook_len = timeline.video_layout(tl)[max(0, len(hook_unit['timeline_items']) - 1 if hook_unit else 0)][1]
        tl, _ = apply('scriptwriter', {'op': 'add_text', 'text': title, 'start': 0, 'duration': round(min(3.0, max(1.0, hook_len)), 3),
                                       'preset': choice, 'position': 'top'})
        tl, _ = apply('scriptwriter', {'op': 'set_meta', 'hook': title})
    elif (m or hook_unit) and not (is_story and not captions):
        limitations.append('No hook title added: no whole spoken clause or brief hook of 40 characters or fewer.')

    # B-roll over long speech moments; the speech audio keeps playing.
    broll = []
    if broll_shots and clips:
        layout = timeline.video_layout(tl)
        shots = sorted((s for s in broll_shots if s['end'] - s['start'] >= 1.5), key=lambda s: -s['score'])
        for u in order:
            if not shots or u['kind'] != 'speech':
                continue
            idx = [i for i, c in enumerate(clips) if c[1] is u]
            if not idx:
                continue
            start, end = layout[idx[0]][0], layout[idx[-1]][1]
            if end - start <= 5:
                continue
            shot = shots.pop(0)
            at = start + 1.5
            length = round(min(3.0, shot['end'] - shot['start'], end - at - 1.0), 3)
            if length < 1.5:
                continue
            tl, ev = apply('editor', {'op': 'add_overlay', 'file': shot['file'], 'in': shot['start'],
                                      'out': round(shot['start'] + length, 3), 'start': round(at, 3), 'layout': 'full', 'volume': 0})
            shot.update(status='chosen', role='b-roll', timeline_items=[ev['target']])
            broll.append({'item': ev['target'], 'file': shot['file'], 'source': [shot['start'], round(shot['start'] + length, 3)],
                          'at': round(at, 3), 'over_unit': u['id']})
    for s in broll_shots:
        if s['status'] != 'chosen':
            s.update(status='rejected', reject_reason='B-roll candidate not needed')
    supplied = _supplied_media(music, images, timeline.duration(tl), apply, has_words)
    snr = {f: speech_noise(infos[f], words[f]) for f in files if f not in broll_files}
    noisy = {f: v for f, v in snr.items() if v is not None and v < NOISY_SNR}
    tl, _ = apply('audio', {'op': 'set_project', 'target_lufs': -14, 'duck': True, **({'denoise': True} if noisy else {})})

    total = timeline.duration(tl)
    if total > target + 1.0:
        limitations.append(f'Timeline is {total:.1f} s, above the {target:.0f} s target.')
    report = {
        'schema': 'zimi.decisions/1', 'job': job, 'method': 'heuristic', 'created': time.time(),
        'request': {'files': files, 'brief': brief, 'fmt': fmt, 'target': target, 'language': language},
        'mode': 'transcript' if has_words else 'visual-energy',
        'subtitles': {'available': bool(captions), 'reason': '' if captions else subtitle_reason},
        'style': {'id': style, 'auto': auto, 'reason': style_reason},
        'files': [{'name': f, 'duration': infos[f]['duration'], 'speech_ratio': round(speech_ratio[f], 3),
                   'role': 'b-roll' if f in broll_files else 'a-roll'} for f in files],
        'units': [{k: u.get(k) for k in ('id', 'file', 'kind', 'start', 'end', 'ranges', 'text', 'score', 'scores',
                                         'hook_score', 'reasons', 'status', 'role', 'reject_reason', 'timeline_items',
                                         *(('act', 'focus', 'beats') if is_story else ()))}
                  for u in units + broll_shots],
        'broll': broll, 'speed_ramps': ramp_count,
        'supplied': supplied,
        'audio': {'speech_to_noise_db': snr, 'denoise': bool(noisy),
                  'reason': f'pauses are less than {NOISY_SNR:.0f} dB below the speech' if noisy else 'speech is clean or not measurable'},
        'selection': 'story' if is_story else 'speech', **({'story': story_report} if is_story else {}),
        'timeline': {'duration': total, 'target': target, 'clips': len(clips), 'captions': len(captions),
                     'order': [u['id'] for u in order]},
        'rules': ['Only the hook may move to the front; everything else stays chronological.',
                  'Story mode: acts are positions in the source; cuts inside a scene keep 0.4 s from scene changes; '
                  'cuts sit on the beat grid; speed ramps on at most two shots; titles only from the brief.'] if is_story else [
                  'Only the hook may move to the front; everything else stays chronological.',
                  'Cuts never fall inside a transcribed word.',
                  f'Pauses over {CUT_GAP} s inside chosen sentences are removed.',
                  'Speed ramps only on footage known to have no speech.'],
        'limitations': limitations,
    }
    path = e.job_dir(job) / 'decisions.json'
    tmp = path.with_name(path.name + f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)
    step(1.0, 'done')
    return report
