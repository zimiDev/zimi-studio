"""ASS (libass) generation for animated titles and captions, plus brand kit loading.

PlayRes equals the output size, so every number below is in output pixels.  Captions are
paged to at most two lines and kept out of the bottom UI zone of vertical video.
"""
from __future__ import annotations

import json
import re
import subprocess

from . import engine as e
from .presets import CAPTION_PRESETS, STYLE_PRESETS, TEXT_PRESETS

WHITE, INK = 'FFFFFF', '10141C'
# libass font sizes are cell heights; these lift preset sizes to phone-readable glyphs
TEXT_SCALE, CAPTION_SCALE = 1.16, 1.24
_HEX = re.compile(r'^#?([0-9a-fA-F]{6})$')
_FONTS: set | None = None


# --------------------------------------------------------------------------- brand

def load_brand(tl):
    """Brand kit of the timeline, or None.  Invalid or missing entries are ignored."""
    bid = tl.get('brand')
    if not bid or not re.fullmatch(r'[a-z0-9-]{1,40}', str(bid)):
        return None
    root = e.LIBRARY / 'brands' / bid
    try:
        data = json.loads((root / 'brand.json').read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            return None
    except (OSError, ValueError):
        return None

    def inside(rel):
        if not isinstance(rel, str) or not rel:
            return None
        p = root / rel
        try:
            if p.is_symlink() or not p.resolve().is_relative_to(root.resolve()):
                return None
        except OSError:
            return None
        return p if p.exists() else None

    colors = {}
    for k, v in (data.get('colors') or {}).items():
        m = _HEX.match(str(v))
        if m:
            colors[k] = m.group(1).upper()
    font = data.get('font_family')
    if not (isinstance(font, str) and re.fullmatch(r'[\w .\-]{1,60}', font)):
        font = None
    logo = inside(data.get('logo'))
    fonts = inside(data.get('fonts_dir', 'fonts'))
    pos = data.get('logo_position')
    return {'id': bid, 'name': str(data.get('name', bid))[:80], 'colors': colors, 'font_family': font,
            'logo': logo if logo and logo.is_file() else None,
            'logo_position': pos if pos in ('tr', 'tl', 'br', 'bl') else 'tr',
            'fonts_dir': fonts if fonts and fonts.is_dir() else None}


def _installed(font):
    global _FONTS
    if _FONTS is None:
        try:
            out = subprocess.run(['fc-list', ':', 'family'], capture_output=True, text=True, timeout=20).stdout
            _FONTS = {name.strip() for line in out.splitlines() for name in line.split(',')}
        except (OSError, subprocess.TimeoutExpired):
            _FONTS = set()
    return font in _FONTS


def theme(tl, brand=None):
    """Resolved colours and font of a timeline (brand overrides the style)."""
    style = STYLE_PRESETS[tl['style']]
    brand = brand if brand is not None else load_brand(tl)
    colors = (brand or {}).get('colors', {})
    if brand and brand.get('font_family'):
        font = brand['font_family']
    else:
        font = style['font_family'] if _installed(style['font_family']) else 'DejaVu Sans'
    return {'font': font, 'accent': colors.get('primary', style['accent']), 'text': colors.get('text', WHITE),
            'box': colors.get('secondary', INK), 'ink': INK, 'style': style}


# --------------------------------------------------------------------------- primitives

def _col(hex6, alpha=0):
    return f'&H{alpha:02X}{hex6[4:6]}{hex6[2:4]}{hex6[0:2]}'


def _inline(hex6):
    return f'&H{hex6[4:6]}{hex6[2:4]}{hex6[0:2]}&'


def _readable_on(hex6, ink=INK):
    r, g, b = (int(hex6[i:i + 2], 16) for i in (0, 2, 4))
    return ink if 0.299 * r + 0.587 * g + 0.114 * b > 140 else WHITE


def escape(text):
    """Neutralize ASS override syntax in user text."""
    text = str(text).replace('\r', '').replace('\\', '\\\u2060').replace('{', '\\{').replace('}', '\\}')
    return text.replace('\n', ' ')


def stamp(t):
    cs = max(0, round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f'{h}:{m:02}:{s:02}.{cs:02}'


def _char_width(font, upper, bold):
    base = 0.62 if 'Mono' in font else 0.46 if 'Narrow' in font or font.startswith('Lato') else 0.53
    if upper:
        base *= 1.2
    elif bold:
        base *= 1.04
    return base


def wrap(tokens, width):
    """Greedy wrap of word tokens into lines of at most ``width`` characters."""
    lines, cur = [], []
    for tok in tokens:
        if cur and len(' '.join(cur + [tok])) > width:
            lines.append(cur)
            cur = []
        cur.append(tok)
    if cur:
        lines.append(cur)
    return lines


def _balance(lines, width):
    """Make a two-line block visually even."""
    if len(lines) != 2:
        return lines
    words = lines[0] + lines[1]
    best = min(range(1, len(words)), key=lambda i: max(len(' '.join(words[:i])), len(' '.join(words[i:]))))
    a, b = words[:best], words[best:]
    if max(len(' '.join(a)), len(' '.join(b))) <= width:
        return [a, b]
    return lines


def _metrics(w, h):
    portrait = h > w * 1.15
    return {'unit': min(w, h), 'portrait': portrait, 'side': int(w * (0.11 if portrait else 0.08)),
            'bottom_safe': 0.21 if portrait else 0.08}


# --------------------------------------------------------------------------- captions

def _timed_words(cap):
    tokens = str(cap['text']).split()
    words = cap.get('words') or []
    a, b = cap['start'], cap['end']
    if len(words) == len(tokens):
        return [(t, max(a, float(x['start'])), min(b, float(x['end']))) for t, x in zip(tokens, words)]
    weights = [len(t) + 2 for t in tokens]
    total, at, out = sum(weights) or 1, a, []
    for t, k in zip(tokens, weights):
        end = at + (b - a) * k / total
        out.append((t, at, end))
        at = end
    return out


def _caption_setup(tl, w, h, th):
    style = th['style']
    pid = tl.get('caption_style') or style['caption_preset']
    cp = CAPTION_PRESETS.get(pid, CAPTION_PRESETS['clean'])
    m = _metrics(w, h)
    upper = cp['upper']
    size = max(10, round(m['unit'] * cp['size'] * CAPTION_SCALE))
    margin = m['side']
    chars = max(8, int((w - 2 * margin) * 0.96 / (size * _char_width(th['font'], upper, cp['bold']))))
    if m['portrait']:
        chars = min(chars, 30)
    else:
        chars = min(chars, 42)
    return pid, cp, size, margin, chars, m


def caption_pages(tl, w, h, th=None):
    """Display pages: [{start, end, lines: [[(token, start, end)]]}] with at most two lines."""
    th = th or theme(tl)
    _, cp, _, _, chars, _ = _caption_setup(tl, w, h, th)
    pages = []
    for cap in sorted(tl['tracks']['captions'], key=lambda c: c['start']):
        words = _timed_words(cap)
        if not words:
            continue
        if cp['upper']:
            words = [(t.upper(), a, b) for t, a, b in words]
        lines = wrap([t for t, _, _ in words], chars)
        grouped, i = [], 0
        for line in lines:
            grouped.append(words[i:i + len(line)])
            i += len(line)
        chunks = [grouped[i:i + 2] for i in range(0, len(grouped), 2)]
        for n, chunk in enumerate(chunks):
            start = cap['start'] if n == 0 else chunk[0][0][1]
            end = cap['end'] if n == len(chunks) - 1 else chunks[n + 1][0][0][1]
            if end <= start:
                continue
            if len(chunk) == 2:
                balanced = _balance([[t for t, _, _ in ln] for ln in chunk], chars)
                flat = chunk[0] + chunk[1]
                chunk = [flat[:len(balanced[0])], flat[len(balanced[0]):]]
            pages.append({'start': start, 'end': end, 'lines': chunk})
    return pages


def _caption_events(tl, w, h, th):
    pid, cp, size, margin, _, m = _caption_setup(tl, w, h, th)
    pos = th['style']['caption_position']
    if pos == 'center':
        an, y = 5, h * (0.60 if m['portrait'] else 0.62)
    elif pos == 'bottom':
        an, y = 2, h * (1 - m['bottom_safe'])
    else:
        an, y = 2, h * (1 - m['bottom_safe'] - (0.045 if m['portrait'] else 0.06))
    x = w // 2
    accent, text = th['accent'], th['text']
    boxed = cp['box'] == 'panel'
    outline = size * (0.22 if boxed else cp['outline'])
    primary = accent if cp['words'] == 'karaoke' else text
    style = ('Cap', th['font'], size, _col(primary), _col(text), _col(INK),
             _col(th['box']) if boxed else _col(INK, 0x70), int(cp['bold']), int(cp['italic']), 4 if boxed else 1,
             0 if boxed else round(outline, 1), round(outline if boxed else size * cp['shadow'], 1), an, margin, margin, 0)
    events = []
    base = f'\\an{an}\\pos({x},{y:.0f})\\q2'

    def add(a, b, body, extra=''):
        if b - a >= 0.01:
            events.append((2, a, b, 'Cap', '{' + base + extra + '}' + body))

    # A heavy outline grows into the gap between words; add hard spaces so words stay visibly separate.
    extra = max(0, round((2 * outline) / (0.26 * size))) if not boxed else 0
    sp = ' ' + '\\h' * extra

    def line_join(parts):
        return '\\N'.join(sp.join(p) for p in parts)

    for page in caption_pages(tl, w, h, th):
        a, b, lines = page['start'], page['end'], page['lines']
        flat = [wd for ln in lines for wd in ln]
        esc = [[escape(t) for t, _, _ in ln] for ln in lines]
        mode = cp['words']
        anim = {'fade': '\\fad(120,80)', 'pop': '\\fscx70\\fscy70\\t(0,110,\\fscx106\\fscy106)\\t(110,180,\\fscx100\\fscy100)',
                'rise': '\\fad(120,80)', 'none': '', 'typewriter': ''}[cp['anim']]
        if cp['anim'] == 'rise':
            anim += f'\\move({x},{y + size * .5:.0f},{x},{y:.0f},0,180)'
        if mode == 'box':
            ink = _readable_on(accent)
            bounds = [a] + [s for _, s, _ in flat[1:]] + [b]
            for k in range(len(flat)):
                parts, i = [], 0
                for ln in esc:
                    row = []
                    for tok in ln:
                        if i == k:
                            tok = (f'{{\\bord{size * .2:.1f}\\3c{_inline(accent)}\\1c{_inline(ink)}\\shad0}}'
                                   f'{tok}{{\\r}}')
                        row.append(tok)
                        i += 1
                    parts.append(row)
                add(bounds[k], bounds[k + 1], line_join(parts))
        elif mode == 'karaoke':
            out, cursor, i = [], a, 0
            for li, ln in enumerate(esc):
                if li:
                    out.append('\\N')
                for j, tok in enumerate(ln):
                    _, s, en = flat[i]
                    s = max(s, cursor)
                    en = max(en, s)
                    gap = round((s - a) * 100) - round((cursor - a) * 100)
                    if gap > 0:
                        out.append(f'{{\\k{gap}}}')
                    out.append(f'{{\\kf{round((en - a) * 100) - round((s - a) * 100)}}}{tok}' + (sp if j < len(ln) - 1 else ''))
                    cursor = en
                    i += 1
            add(a, b, ''.join(out), '\\fad(80,60)')
        elif mode == 'pop':
            parts, i = [], 0
            for ln in esc:
                row = []
                for tok in ln:
                    s = max(0, round((flat[i][1] - a) * 1000))
                    nxt = round((flat[i + 1][1] - a) * 1000) if i + 1 < len(flat) else round((b - a) * 1000)
                    hide = f'\\alpha&HFF&\\t({s},{s + 1},\\alpha&H00&)' if s else '\\alpha&H00&'
                    row.append(f'{{{hide}\\fscx60\\fscy60\\1c{_inline(accent)}'
                               f'\\t({s},{s + 130},\\fscx100\\fscy100)\\t({nxt},{nxt + 1},\\1c{_inline(text)})}}{tok}')
                    i += 1
                parts.append(row)
            add(a, b, line_join(parts))
        elif mode == 'two-tone':
            if len(esc) == 2:
                body = ' '.join(esc[0]) + f'\\N{{\\1c{_inline(accent)}}}' + ' '.join(esc[1])
            else:
                cut = max(1, len(esc[0]) // 2)
                body = ' '.join(esc[0][:cut]) + f' {{\\1c{_inline(accent)}}}' + ' '.join(esc[0][cut:])
            add(a, b, body, anim)
        elif mode == 'impact':
            longest = max((t for ln in esc for t in ln), key=len)
            done = False
            parts = []
            for ln in esc:
                row = []
                for tok in ln:
                    if tok == longest and not done:
                        tok, done = f'{{\\1c{_inline(accent)}}}{tok}{{\\1c{_inline(text)}}}', True
                    row.append(tok)
                parts.append(row)
            add(a, b, line_join(parts), anim)
        elif cp['anim'] == 'typewriter':
            raw = [[t for t, _, _ in ln] for ln in lines]
            add(a, b, _typewriter(raw, min(1.2, (b - a) * .6)))
        else:
            add(a, b, line_join(esc), anim)
    return [style], events


def _typewriter(lines, span):
    total = sum(len(' '.join(ln)) for ln in lines) or 1
    step, i, rows = span * 1000 / total, 0, []
    for ln in lines:
        row = []
        for ch in ' '.join(ln):
            t = round(i * step)
            row.append(f'{{\\alpha&HFF&\\t({t},{t + 1},\\alpha&H00&)}}{escape(ch) if ch != " " else " "}')
            i += 1
        rows.append(''.join(row))
    return '\\N'.join(rows)


# --------------------------------------------------------------------------- titles

def _clear_of_captions(position, item, captions, caption_position):
    """Move a low title out of the caption band when both are on screen together."""
    a, b = item['start'], item['start'] + item['duration']
    if not any(c['start'] < b and c['end'] > a for c in captions):
        return position
    if caption_position == 'center':
        return 'bottom' if position == 'lower' else position
    return 'lower' if position == 'bottom' else position


def _text_events(item, index, w, h, th, static=False, captions=()):
    pid = item.get('preset', 'title')
    tp = TEXT_PRESETS.get(pid, TEXT_PRESETS['title'])
    style = th['style']
    m = _metrics(w, h)
    font = 'DejaVu Serif' if tp['serif'] and 'Serif' not in th['font'] else th['font']
    upper = tp['upper'] or (style['case'] == 'upper' and pid in ('title', 'title-pop', 'end-card', 'word-stagger'))
    size = max(10, round(m['unit'] * tp['size'] * TEXT_SCALE))
    text = item['text'].upper() if upper else item['text']
    if tp['accent_part'] == 'quote':
        text = f'“{text}”'
    if tp['accent_part'] == 'chevron':
        text = f'› {text}'
    margin = m['side']
    usable = w - 2 * margin
    cw = _char_width(font, upper, tp['bold'])
    words = text.split() or [' ']
    # shrink until it fits three lines and the longest word fits one
    while True:
        chars = max(6, int(usable * 0.94 / (size * cw)))
        lines = wrap(words, chars)
        if (len(lines) <= 3 and max(map(len, words)) <= chars) or size <= m['unit'] * 0.028:
            break
        size = int(size * 0.92)
    lines = _balance(lines, chars)

    align = tp['align']
    position = item.get('position') or tp['position'] or 'top'
    position = _clear_of_captions(position, item, captions, style['caption_position'])
    portrait = m['portrait']
    anim_name = tp['anim']
    row = {'top': (8, 0.13 if portrait else 0.09), 'center': (5, 0.45),
           'lower': (2, (0.765 if anim_name == 'kinetic' else 0.63) if portrait else 0.76), 'bottom': (2, 0.785 if portrait else 0.91)}[position]
    an, y = row[0], h * row[1]
    x = w // 2
    if align == 'left':
        an -= 1
        x = margin + round(size * 0.3)

    accent, ink = th['accent'], INK
    fill = {'text': th['text'], 'ink': _readable_on(accent), 'hollow': th['text']}[tp['fill']]
    box = tp['box']
    primary, primary_alpha = fill, 0
    outline_colour = accent if tp['outline_colour'] == 'accent' else ink
    if tp['fill'] == 'hollow':
        primary, primary_alpha = ink, 0x60  # tinted see-through fill keeps outlined type legible
    border = 4 if box else 1
    outline = 0 if box else size * tp['outline']
    back = _col(accent if box == 'accent' else th['box']) if box else _col(INK, 0x70)
    shadow = size * (0.22 if box else tp['shadow'])
    name = f'T{index}'
    ass_style = (name, font, size, _col(primary, primary_alpha), _col(accent), _col(outline_colour),
                 back, int(tp['bold'] and not font.endswith(('Black', 'Heavy'))), int(tp['italic']),
                 border, round(outline, 1), round(shadow, 1), an, margin, margin,
                 round(size * tp['spacing'], 1))

    a = item['start']
    b = a + item['duration']
    anim = '' if static else tp['anim']
    tags = f'\\an{an}\\q2'
    fade = '' if static or tp['anim'] == 'kinetic' else '\\fad(160,140)'
    d = size * 0.7
    if anim == 'rise':
        tags += f'\\move({x},{y + d:.0f},{x},{y:.0f},0,260)'
    elif anim == 'slide-left':
        tags += f'\\move({x - w * .16:.0f},{y:.0f},{x},{y:.0f},0,300)'
    else:
        tags += f'\\pos({x},{y:.0f})'
    if anim == 'pop':
        tags += '\\fscx55\\fscy55\\t(0,170,\\fscx108\\fscy108)\\t(170,260,\\fscx100\\fscy100)'
    elif anim == 'slam':
        tags += '\\fscx190\\fscy190\\t(0,150,0.6,\\fscx100\\fscy100)'
    elif anim == 'swing':
        tags += '\\frz-9\\t(0,200,\\frz4)\\t(200,340,\\frz0)'
    elif anim == 'kinetic':       # slam from 185 %, overshoot, settle with a slight tilt
        tags += '\\fscx185\\fscy185\\frz-7\\t(0,120,0.6,\\fscx90\\fscy90\\frz3)\\t(120,240,\\fscx100\\fscy100\\frz0)'
    elif anim == 'wipe':
        tags += f'\\clip(0,0,0,{h})\\t(0,380,\\clip(0,0,{w},{h}))'
    tags += fade

    esc = [[escape(t) for t in ln] for ln in lines]
    part = tp['accent_part']
    # Heavy outlines grow into word gaps; widen the gap with hard spaces (same rule as captions).
    sp = ' ' + '\\h' * (max(0, round((2 * outline) / (0.26 * size))) if outline else 0)
    if anim == 'typewriter':
        body = _typewriter(lines, min(1.4, item['duration'] * .6))
    elif anim == 'stagger':
        rows, i = [], 0
        for ln in esc:
            r = []
            for tok in ln:
                t = i * 130
                colour = accent if i % 3 == 2 else fill
                r.append(f'{{\\1c{_inline(colour)}\\alpha&HFF&\\t({t},{t + 180},\\alpha&H00&)}}{tok}')
                i += 1
            rows.append(sp.join(r))
        body = '\\N'.join(rows)
    else:
        rows = [list(ln) for ln in esc]
        if part == 'last-word':
            rows[-1][-1] = f'{{\\1c{_inline(accent)}}}{rows[-1][-1]}'
        elif part == 'first-word':
            rows[0][0] = f'{{\\1c{_inline(accent)}}}{rows[0][0]}{{\\1c{_inline(fill)}}}'
        elif part == 'first-word-big':
            rows[0][0] = f'{{\\1c{_inline(accent)}\\fs{round(size * 1.5)}}}{rows[0][0]}{{\\1c{_inline(fill)}\\fs{size}}}'
        elif part == 'chevron':
            rows[0][0] = f'{{\\1c{_inline(accent)}}}{rows[0][0]}{{\\1c{_inline(fill)}}}'
        elif part == 'keyword':           # the longest word carries the accent
            _, i, j = max((sum(c.isalnum() for c in tok), i, j)
                          for i, row in enumerate(rows) for j, tok in enumerate(row))
            rows[i][j] = f'{{\\1c{_inline(accent)}}}{rows[i][j]}{{\\1c{_inline(fill)}}}'
        elif part == 'quote':
            rows[0][0] = f'{{\\1c{_inline(accent)}}}“{{\\1c{_inline(fill)}}}' + rows[0][0][1:]
            rows[-1][-1] = rows[-1][-1][:-1] + f'{{\\1c{_inline(accent)}}}”'
        body = '\\N'.join(sp.join(r) for r in rows)
    styles = [ass_style]
    events = [(3, a, b, name, '{' + tags + '}' + body)]
    if anim == 'kinetic' and b - a > 0.4:
        # two-frame shake where the slam lands, then the settled line
        step = 1 / 30
        hit = a + 0.12
        jolt = size * 0.14
        rest = f'\\an{an}\\q2\\pos({x},{y:.0f})'
        events = [(3, a, hit, name, '{' + tags + '}' + body)]
        for n, sign in enumerate((1, -1)):
            events.append((3, hit + n * step, hit + (n + 1) * step, name,
                           f'{{\\an{an}\\q2\\pos({x + sign * jolt:.0f},{y - sign * jolt * 0.6:.0f})\\fscx92\\fscy92\\frz{sign * 2}}}' + body))
        events.append((3, hit + 2 * step, b, name,
                       '{' + rest + '\\fscx92\\fscy92\\t(0,110,\\fscx100\\fscy100)\\t(' +
                       f'{max(0, int((b - hit - 2 * step) * 1000) - 140)},{int((b - hit - 2 * step) * 1000)},\\alpha&HFF&)}}' + body))
    if part == 'bar':
        block = size * (len(lines))
        top = y if an in (7, 8, 9) else y - block / 2 if an in (4, 5, 6) else y - block
        if align == 'left':
            bx, by, bw, bh = margin - round(size * .25), top - size * .2, max(4, round(size * .16)), block + size * .4
        else:
            bw, bh = round(size * 1.9), max(4, round(size * .13))
            bx = (w - bw) // 2
            by = top - size * .38 if position != 'center' else top + block + size * .3
        shape = f'm 0 0 l {bw:.0f} 0 {bw:.0f} {bh:.0f} 0 {bh:.0f}'
        events.append((4, a, b, name, f'{{\\an7\\pos({bx:.0f},{by:.0f})\\p1\\1c{_inline(accent)}\\1a&H00&\\bord0\\shad0'
                                      f'{fade}}}{shape}{{\\p0}}'))
        if border == 4:
            # a box-style row would also box the drawing; give it a plain style
            plain = (name + 'B',) + ass_style[1:9] + (1, 0, 0, 7, 0, 0, 0)
            styles.append(plain)
            events[-1] = events[-1][:3] + (plain[0], events[-1][4])
    return styles, events


# --------------------------------------------------------------------------- document

def _document(w, h, styles, events):
    head = ['[Script Info]', 'ScriptType: v4.00+', f'PlayResX: {w}', f'PlayResY: {h}', 'WrapStyle: 0',
            'ScaledBorderAndShadow: yes', 'YCbCr Matrix: TV.709', '', '[V4+ Styles]',
            'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, '
            'Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, '
            'MarginL, MarginR, MarginV, Encoding']
    for name, font, size, pri, sec, out, back, bold, italic, border, outline, shadow, an, ml, mr, spacing in styles:
        head.append(f'Style: {name},{font},{size},{pri},{sec},{out},{back},{-bold},{-italic},0,0,100,100,{spacing},0,'
                    f'{border},{outline},{shadow},{an},{ml},{mr},0,1')
    head += ['', '[Events]', 'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text']
    for layer, a, b, style, text in events:
        head.append(f'Dialogue: {layer},{stamp(a)},{stamp(b)},{style},,0,0,0,,{text}')
    return '\n'.join(head) + '\n'


def build_ass(tl, width, height, brand=None):
    """Complete ASS document for the text track and captions of a timeline."""
    th = theme(tl, brand)
    styles, events = [], []
    for i, item in enumerate(tl['tracks']['text']):
        s, ev = _text_events(item, i, width, height, th, captions=tl['tracks']['captions'])
        styles += s
        events += ev
    if tl['tracks']['captions']:
        s, ev = _caption_events(tl, width, height, th)
        styles += s
        events += ev
    return _document(width, height, styles, events)


def build_cover_ass(tl, width, height, brand=None):
    """Static end-card style title for the cover image."""
    th = theme(tl, brand)
    item = {'text': tl['meta'].get('cover_text', ''), 'start': 0, 'duration': 10, 'preset': 'end-card',
            'position': 'center'}
    return _document(width, height, *_text_events(item, 0, width, height, th, static=True))
