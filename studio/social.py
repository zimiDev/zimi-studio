"""Template-based, transcript-grounded social copy and cover-time picking.

No language model and no trend data: the text is assembled from words that were spoken or typed
in the brief, a fixed call-to-action template, a small curated hashtag table and, when the brief or
the media tags carry one, a credit line.
"""
from __future__ import annotations

import json
import re
import subprocess
from collections import Counter

from . import analysis
from . import engine as e
from . import story
from . import timeline
from .autoedit import STOPWORDS, _tokens

CTA = {
    'en': 'Save this and share your thoughts in the comments.',
    'uz': "Saqlab qo'ying va fikringizni izohda yozing.",
    'ru': 'Сохраните и напишите своё мнение в комментариях.',
}
EXTRA_STOP = {'they', 'them', 'there', 'here', 'what', 'when', 'will', 'just', 'like', 'very', 'some', 'then', 'than',
              'have', 'been', 'were', 'because', 'bilan', 'uchun', 'lekin', 'ham', 'emas', 'kerak', 'bo\'lib',
              'qilib', 'shunday', 'только', 'когда', 'если', 'очень', 'чтобы', 'потому', 'можно', 'нужно'}


def _language(tl, text):
    if tl.get('language') in CTA:
        return tl['language']
    if re.search('[а-яё]', text.lower()):
        return 'ru'
    if re.search(r"o['‘ʻ’]|g['‘ʻ’]|\b(va|bu|uchun|bilan)\b", text.lower()):
        return 'uz'
    return 'en'


def _first_sentence(text):
    return re.split(r'(?<=[.?!…])\s+', text.strip())[0] if text.strip() else ''


# Words that describe the request, not the subject: never a hashtag.
TAG_STOP = {'instagram', 'reels', 'reel', 'trend', 'trending', 'soniya', 'soniyali', 'sekund', 'sekundlik', 'kuchli',
            'hook', 'birinchi', 'kesim', 'kesimlar', 'lahzalar', 'lahza', 'kulgili', 'harakatli', 'video', 'videoni',
            'montaj', 'tayyorla', 'tayyorlab', 'qiling', 'mosla', 'matn', 'matnlar', 'titles', 'title', 'text',
            'second', 'seconds', 'short', 'shorts', 'assemble', 'please', 'strong', 'first', 'quick', 'footage',
            'сделай', 'сделайте', 'видео', 'ролик', 'секунд', 'секунды', 'монтаж', 'сильный', 'первые', 'быстрые',
            'нарезка', 'тренд', 'рилс', 'инстаграм', 'foundation', 'license', 'credit', 'commons', 'creative'}
TAG_STEMS = ('soniya', 'sekund', 'kesim', 'lahza', 'video', 'montaj', 'секунд', 'монтаж', 'видео', 'ролик')
FORMAT_TAGS = {'9:16': '#reels', '1:1': '#video', '16:9': '#video'}
STYLE_TAGS = {'recipe-quick': ('#recipe', '#food'), 'food-process': ('#food',), 'travel-story': ('#travel',),
              'fitness-technique': ('#fitness', '#workout'), 'tutorial-steps': ('#tutorial', '#howto'),
              'podcast-highlights': ('#podcast',), 'podcast-intro': ('#podcast',), 'saas-demo': ('#software',),
              'minimal-product': ('#product',), 'product-unboxing': ('#unboxing',), 'vlog-montage': ('#vlog',)}
TOPIC_TAGS = (      # word starts -> tags
    (('animation', 'animated', 'animatsiya', 'multfilm', 'cartoon', 'blender', 'анимац', 'мультфильм'),
     ('#animation', '#shortfilm')),
    (('recipe', 'retsept', 'рецепт', 'ovqat', 'taom'), ('#recipe', '#food')),
    (('travel', 'sayohat', 'путешеств'), ('#travel',)),
    (('fitness', 'workout', 'mashq', 'тренировк'), ('#fitness',)),
    (('tutorial', 'lesson', 'dars', 'урок'), ('#tutorial',)),
    (('podcast', 'подкаст', 'suhbat', 'интервью'), ('#podcast',)),
    (('product', 'mahsulot', 'товар'), ('#product',)),
)


def _hashtags(brief, transcript, tl=None):
    """Curated format/style/topic tags plus at most two subject words from the brief or the speech."""
    stop = STOPWORDS | EXTRA_STOP | TAG_STOP
    tl = tl or {}
    words = _tokens(brief) + _tokens(transcript)
    tags = [FORMAT_TAGS.get(tl.get('format'), '#reels')]
    tags += STYLE_TAGS.get(tl.get('style'), ())
    for starts, extra in TOPIC_TAGS:
        if any(w.startswith(starts) for w in words):
            tags += extra
    # Title lines are sentences and the rights holder is not a topic: neither supplies subject words.
    rest = str(brief or '')
    for line in story.title_lines(brief):
        rest = rest.replace(line, ' ')
    rest = re.sub(r'(?i)(©|\(c\))[^\n]*', ' ', rest)

    def usable(tok):
        # Inflected forms of request words ("soniyada", "секунды") are request words too.
        return len(tok) >= 5 and tok not in stop and not tok.startswith(TAG_STEMS) and re.fullmatch(r'[^\W\d_]+', tok)
    spoken = Counter(t for t in _tokens(transcript) if usable(t))
    nouns = [t for t in _tokens(rest) if usable(t)] + [t for t, n in spoken.most_common() if n >= 2]
    tags += ['#' + t for t in list(dict.fromkeys(nouns))[:2]]
    return list(dict.fromkeys(tags))[:5]


def credit_line(brief, media_text=''):
    """A "Video: ... © ..." line copied from a credit in the brief or media tags; '' when there is none."""
    for text in (brief, media_text):
        for line in re.split(r'\n|(?<=[.!?…])\s+(?=\S)', str(text or '')):
            if not story.CREDIT.search(line):
                continue
            line = ' '.join(line.split()).strip(' "“”«»').rstrip(' .,;')
            line = re.sub(r'(?i)\(c\)', '©', line)
            line = re.sub(r'(?i)\bcc[ -]by\b', 'CC BY', line)
            if not re.match(r'(?i)(video|music|credit|footage|©)\b', line):
                line = 'Video: ' + line
            return line[:200]
    return ''


def _media_credits(tl):
    """Copyright/licence tags of the source files used, as one text."""
    out = []
    for name in dict.fromkeys(i['file'] for i in tl['tracks']['video']):
        try:
            data = json.loads(e.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags', '-of', 'json',
                                     timeline.media_path(name)]).stdout)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError):
            continue
        tags = {k.lower(): v for k, v in (data.get('format', {}).get('tags') or {}).items()}
        out += [tags[k] for k in ('copyright', 'license', 'comment', 'description') if story.CREDIT.search(tags.get(k, ''))]
    return '\n'.join(out)


def package_copy(tl, transcript_text=None, brief='', media_text='') -> dict:
    """{post_caption, cta, cover_time, cover_text, hashtags, generated_by:'template'}.

    ``transcript_text`` defaults to the timeline's captions. ``cover_time`` is taken from the
    timeline meta (use ``pick_cover_time(job)`` to measure one).
    """
    captions = ' '.join(c['text'] for c in tl['tracks']['captions'])
    text = ' '.join((transcript_text or captions).split())
    lang = _language(tl, captions or text or brief)
    hook = tl['meta'].get('hook') or (tl['tracks']['text'][0]['text'] if tl['tracks']['text'] else '')
    # The opening line of the edit (captions) comes before any title or brief wording.
    lead = _first_sentence(captions or text) or hook
    if len(lead) > 200:
        lead = lead[:200].rsplit(' ', 1)[0] + '…'
    cover = hook
    if not cover:
        cover = re.split(r'(?<=[,;:.?!…])\s', lead)[0].rstrip(' ,;:.') if lead else ''
    if len(cover) > 40:
        cover = ''
    cta = CTA[lang]
    tags = _hashtags(brief, text, tl)
    post = '\n\n'.join(p for p in (lead, cta, credit_line(brief, media_text), ' '.join(tags)) if p)
    return {'post_caption': post[:2200], 'cta': cta, 'cover_time': tl['meta'].get('cover_time'),
            'cover_text': cover, 'hashtags': tags, 'generated_by': 'template'}


def pick_cover_time(job) -> float:
    """Timeline time of the sharpest, well-exposed source frame, away from fades, cuts and B-roll."""
    tl = timeline.load(job)
    items = tl['tracks']['video']
    total = timeline.duration(tl)
    fallback = round(min(0.5, total / 2), 3)
    hidden = [(o['start'], o['start'] + o['out'] - o['in']) for o in tl['tracks']['overlay']]
    best = (0.0, fallback)
    for item, (start, end) in zip(items, timeline.video_layout(tl)):
        try:
            info = analysis.analyze(item['file'])
        except (ValueError, RuntimeError, OSError):
            continue
        ramp = item.get('ramp')
        speed = (ramp['from'] + ramp['to']) / 2 if ramp else item.get('speed', 1.0)
        step = info.get('sample_interval', 0.5)
        for i, sharp in enumerate(info['sharpness']):
            s = i * step
            if not item['in'] <= s < item['out']:
                continue
            t = start + (s - item['in']) / speed
            if t < 0.3 or t < start + 0.35 or t > end - 0.35 or any(a <= t <= b for a, b in hidden):
                continue
            exposure = max(0.0, 1 - abs(info['brightness'][i] - 0.5) * 2)
            score = sharp * (0.3 + 0.7 * exposure)
            if score > best[0]:
                best = (score, round(t, 3))
    return best[1]


def apply(job, brief='', transcript_text=None) -> dict:
    """Generate copy and store it on the timeline through ``set_meta`` (stage: scriptwriter)."""
    tl = timeline.load(job)
    data = package_copy(tl, transcript_text, brief, _media_credits(tl))
    data['cover_time'] = pick_cover_time(job)
    timeline.apply_op(job, {'op': 'set_meta', 'post_caption': data['post_caption'], 'cta': data['cta'],
                            'cover_time': data['cover_time'], 'cover_text': data['cover_text']},
                      {'origin': 'stage', 'agent': 'scriptwriter', 'agent_id': 'stage:scriptwriter'})
    return data
