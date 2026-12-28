"""Brand kits (library/brands/<id>/) and reusable media-free templates (library/templates/)."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import time
from collections import Counter

from . import engine as e
from . import timeline

ID_RE = re.compile(r'[a-z0-9-]{1,40}')
COLOR_RE = re.compile(r'#[0-9A-Fa-f]{6}')
COLOR_KEYS = ('primary', 'secondary', 'text', 'background')
LOGO_POSITIONS = ('tr', 'tl', 'br', 'bl')
MAX_FONT, MAX_LOGO, MAX_FONTS = 10 * 1024 * 1024, 5 * 1024 * 1024, 12
SFNT_MAGIC = (b'\x00\x01\x00\x00', b'OTTO', b'true')
PNG_MAGIC, JPEG_MAGIC = b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff'
DEFAULT_FONT = 'DejaVu Sans'
TEMPLATE_PLACEHOLDERS = ('{hook}', '{cta}', '{brand}')


class BrandError(ValueError):
    """Rejected brand or template input. The message is safe to show to the operator."""


# --------------------------------------------------------------------------- helpers

def _id(value):
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise BrandError('Id must be 1-40 characters of a-z, 0-9 and "-"')
    return value


def _slug(name):
    return re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:40].strip('-') or 'item-' + secrets.token_hex(3)


def _line(value, name, limit, required=True):
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise BrandError(f'{name} must be text')
    v = ' '.join(''.join(c if c.isprintable() else ' ' for c in value).split())
    if required and not v:
        raise BrandError(f'{name} is required')
    if len(v) > limit:
        raise BrandError(f'{name} exceeds {limit} characters')
    return v


def _fraction(value, name, lo, hi):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise BrandError(f'{name} must be a number from {lo} to {hi}')
    return round(float(value), 3)


def _write_json(path, data):
    tmp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


# --------------------------------------------------------------------------- fonts

def font_family_name(data):
    """Family name (name table ID 1, else 16) of a TrueType/OpenType font, in pure Python."""
    if data[:4] not in SFNT_MAGIC:
        raise BrandError('Not a TrueType/OpenType font')
    try:
        tables = struct.unpack_from('>H', data, 4)[0]
        for i in range(tables):
            tag, _, offset, length = struct.unpack_from('>4sIII', data, 12 + 16 * i)
            if tag == b'name':
                break
        else:
            raise BrandError('Font has no name table')
        table = data[offset:offset + length]
        _, count, strings = struct.unpack_from('>HHH', table, 0)
        best = None
        for i in range(count):
            platform, _, language, name_id, size, start = struct.unpack_from('>6H', table, 6 + 12 * i)
            if name_id not in (1, 16):
                continue
            raw = table[strings + start:strings + start + size]
            if len(raw) != size:
                continue
            value = raw.decode('utf-16-be' if platform in (0, 3) else 'latin-1', 'ignore').strip()
            if not value or len(value) > 100 or not value.isprintable():
                continue
            # Prefer ID 1 (what libass matches first), then Windows en-US.
            rank = (name_id != 1, not (platform == 3 and language == 0x409), platform != 3)
            if best is None or rank < best[0]:
                best = (rank, value)
    except struct.error:
        raise BrandError('Font file is truncated or corrupt') from None
    if best is None:
        raise BrandError('Font has no readable family name')
    return best[1]


def installed_families():
    try:
        out = subprocess.run(['fc-list', ':', 'family'], check=True, capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {name.strip() for line in out.splitlines() for name in line.split(',') if name.strip()}


def brand_families(brand_id):
    out = []
    folder = e.LIBRARY / 'brands' / _id(brand_id) / 'fonts'
    for p in sorted(folder.glob('*')) if folder.is_dir() else []:
        if p.suffix.lower() in ('.ttf', '.otf') and p.is_file() and not p.is_symlink():
            try:
                out.append(font_family_name(p.read_bytes()))
            except BrandError:
                continue
    return out


def _resolve_family(brand_id, family):
    family = _line(family, 'font_family', 100)
    for candidate in brand_families(brand_id) + sorted(installed_families()):
        if candidate.lower() == family.lower():
            return candidate
    raise BrandError(f'Font "{family}" is neither installed nor in this brand\'s fonts/ folder')


# --------------------------------------------------------------------------- brand kits

def brand_dir(brand_id, must_exist=True):
    d = e.LIBRARY / 'brands' / _id(brand_id)
    if d.is_symlink() or (must_exist and not (d / 'brand.json').is_file()):
        raise BrandError('No such brand')
    return d


def _validate_brand(brand_id, data):
    colors = data.get('colors')
    if not isinstance(colors, dict) or set(colors) != set(COLOR_KEYS) \
            or not all(isinstance(v, str) and COLOR_RE.fullmatch(v) for v in colors.values()):
        raise BrandError('colors needs primary, secondary, text and background as #RRGGBB')
    position = data.get('logo_position', 'tr')
    if position not in LOGO_POSITIONS:
        raise BrandError('logo_position must be tr, tl, br or bl')
    _, _, text_presets, caption_presets = timeline._registry()
    presets = {}
    for key, allowed in (('caption_preset', caption_presets), ('text_preset', text_presets)):
        if data.get(key):
            if data[key] not in allowed:
                raise BrandError(f'Unknown {key}')
            presets[key] = data[key]
        else:
            presets[key] = None
    return {
        'id': brand_id,
        'name': _line(data.get('name'), 'name', 80),
        'colors': {k: colors[k].upper() for k in COLOR_KEYS},
        'font_family': _resolve_family(brand_id, data.get('font_family') or DEFAULT_FONT),
        'fonts_dir': 'fonts',
        'logo': 'logo.png' if (e.LIBRARY / 'brands' / brand_id / 'logo.png').is_file() else None,
        'logo_position': position,
        'logo_scale': _fraction(data.get('logo_scale', 0.12), 'logo_scale', 0.05, 0.3),
        'safe_margin': _fraction(data.get('safe_margin', 0.05), 'safe_margin', 0.0, 0.2),
        **presets,
        'intro_text': _line(data.get('intro_text'), 'intro_text', 80, required=False) or None,
        'outro_cta': _line(data.get('outro_cta'), 'outro_cta', 80, required=False) or None,
    }


def create_brand(data):
    if not isinstance(data, dict):
        raise BrandError('Brand data must be an object')
    brand_id = _id(data.get('id') or _slug(_line(data.get('name'), 'name', 80)))
    d = brand_dir(brand_id, must_exist=False)
    if (d / 'brand.json').exists():
        raise BrandError('Brand id already exists')
    brand = _validate_brand(brand_id, data)
    (d / 'fonts').mkdir(parents=True, exist_ok=True)
    _write_json(d / 'brand.json', brand)
    return brand


def get_brand(brand_id):
    p = brand_dir(brand_id) / 'brand.json'
    return json.loads(p.read_text(encoding='utf-8'))


def update_brand(brand_id, data):
    if not isinstance(data, dict):
        raise BrandError('Brand data must be an object')
    old = get_brand(brand_id)
    merged = {**old, **data}
    if isinstance(data.get('colors'), dict):
        merged['colors'] = {**old['colors'], **data['colors']}
    brand = _validate_brand(brand_id, merged)  # id, logo and fonts_dir are never taken from input
    _write_json(brand_dir(brand_id) / 'brand.json', brand)
    return brand


def list_brands():
    root = e.LIBRARY / 'brands'
    out = []
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        if ID_RE.fullmatch(d.name):
            try:
                out.append(get_brand(d.name))
            except (ValueError, OSError):
                continue
    return out


def add_font(brand_id, filename, data):
    """Store a .ttf/.otf in the brand. Returns {'file', 'family'}."""
    d = brand_dir(brand_id)
    if not isinstance(filename, str) or '/' in filename or '\\' in filename or '..' in filename:
        raise BrandError('Unsafe font file name')
    stem, ext = os.path.splitext(filename)
    ext = ext.lower()
    if ext not in ('.ttf', '.otf'):
        raise BrandError('Only .ttf and .otf fonts are accepted')
    if not isinstance(data, bytes) or not 12 < len(data) <= MAX_FONT:
        raise BrandError('Font must be 10 MB or smaller')
    family = font_family_name(data)
    stem = re.sub(r'[^A-Za-z0-9_-]+', '-', stem).strip('-')[:60] or 'font'
    folder = d / 'fonts'
    folder.mkdir(exist_ok=True)
    target = folder / (stem + ext)
    if target.is_symlink():
        raise BrandError('Unsafe font target')
    if not target.exists() and len(list(folder.iterdir())) >= MAX_FONTS:
        raise BrandError(f'At most {MAX_FONTS} fonts per brand')
    target.write_bytes(data)
    return {'file': target.name, 'family': family}


def set_logo(brand_id, data):
    """Store a PNG or JPEG logo as logo.png (re-encoded by FFmpeg). SVG is rejected."""
    d = brand_dir(brand_id)
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_LOGO:
        raise BrandError('Logo must be 5 MB or smaller')
    if data.startswith(PNG_MAGIC):
        demuxer = 'png_pipe'
        if len(data) < 24 or max(struct.unpack('>II', data[16:24])) > 8192:
            raise BrandError('Logo dimensions must not exceed 8192 px')
    elif data.startswith(JPEG_MAGIC):
        demuxer = 'jpeg_pipe'
    else:
        raise BrandError('Logo must be a PNG or JPEG file')
    target, tmp = d / 'logo.png', d / f'.logo.{os.getpid()}.png'
    if target.is_symlink():
        raise BrandError('Unsafe logo target')
    try:
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-max_pixels', '40000000', '-f', demuxer, '-i', 'pipe:0',
                        '-frames:v', '1', '-map_metadata', '-1', '-f', 'image2', '-c:v', 'png', str(tmp)],
                       input=data, check=True, capture_output=True, timeout=60)
        os.replace(tmp, target)
    except (subprocess.SubprocessError, OSError):
        raise BrandError('Logo image could not be decoded') from None
    finally:
        tmp.unlink(missing_ok=True)
    brand = get_brand(brand_id)
    brand['logo'] = 'logo.png'
    _write_json(d / 'brand.json', brand)
    return brand


def delete_brand(brand_id):
    d = brand_dir(brand_id)
    shutil.rmtree(d)
    return True


# --------------------------------------------------------------------------- templates

def _template_path(template_id):
    return e.LIBRARY / 'templates' / f'{_id(template_id)}.json'


def save_template_from_timeline(tl, name):
    """Keep only look-and-structure settings. No media names, ranges or item ids are stored."""
    name = _line(name, 'name', 80)
    meta = tl.get('meta') or {}
    texts = []
    for it in tl['tracks']['text']:
        text = it['text']
        for placeholder, value in (('{hook}', meta.get('hook')), ('{cta}', meta.get('cta'))):
            if value and text == value:
                text = placeholder
        texts.append({'text': text, 'start': it['start'], 'duration': it['duration'],
                      'preset': it.get('preset', 'title'), 'position': it.get('position', 'top')})
    video = tl['tracks']['video']
    used = Counter((it['transition']['type'], it['transition']['duration']) for it in video[1:]
                   if (it.get('transition') or {}).get('type', 'cut') != 'cut')
    kind, seconds = used.most_common(1)[0][0] if used else ('cut', 0.0)
    effects = [it.get('effect', 'none') for it in video][:12]
    am = tl.get('audio_master') or {}
    base = _slug(name)
    template_id = base
    n = 1
    while _template_path(template_id).exists():
        n += 1
        template_id = f'{base[:36]}-{n}'
    template = {'id': template_id, 'name': name, 'created': time.time(), 'format': tl['format'], 'style': tl['style'],
                'brand': tl.get('brand'), 'caption_style': tl.get('caption_style'), 'text': texts,
                'audio_master': {k: am[k] for k in ('target_lufs', 'denoise', 'duck') if k in am},
                'transition': {'type': kind, 'duration': seconds},
                'effects': effects if any(x != 'none' for x in effects) else []}
    path = _template_path(template_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(path, template)
    return template


def get_template(template_id):
    p = _template_path(template_id)
    if p.is_symlink() or not p.is_file():
        raise BrandError('No such template')
    return json.loads(p.read_text(encoding='utf-8'))


def list_templates():
    root = e.LIBRARY / 'templates'
    out = []
    for p in sorted(root.glob('*.json')) if root.is_dir() else []:
        if ID_RE.fullmatch(p.stem):
            try:
                out.append(get_template(p.stem))
            except (ValueError, OSError):
                continue
    return out


def apply_template(job, template_id, actor=None, values=None):
    """Apply a template to an existing timeline through ``timeline.apply_op`` only.

    Returns {'template', 'applied', 'skipped': [reasons], 'timeline'}. Text items are added,
    so applying twice duplicates them (each step is undoable).
    """
    t = get_template(template_id)
    tl = timeline.load(job)
    values = values or {}
    _, transitions, text_presets, caption_presets = timeline._registry()
    origin = (actor or {}).get('origin', 'user')
    applied, skipped = 0, []

    def run(op):
        nonlocal tl, applied
        tl, _ = timeline.apply_op(job, {**op, '_origin': origin}, actor)
        applied += 1

    brand = None
    if t.get('brand'):
        try:
            brand = get_brand(t['brand'])
        except BrandError:
            skipped.append(f'brand "{t["brand"]}" not found')
    elif tl.get('brand'):
        try:
            brand = get_brand(tl['brand'])
        except BrandError:
            pass

    project = {'op': 'set_project', 'format': t['format'], 'style': t['style'], **(t.get('audio_master') or {})}
    if brand:
        project['brand'] = brand['id']
    caption = t.get('caption_style')
    if caption is None or caption in caption_presets:
        project['caption_style'] = caption
    else:
        skipped.append(f'caption style "{caption}" unavailable')
    run(project)

    effects = t.get('effects') or []
    transition = t.get('transition') or {'type': 'cut', 'duration': 0}
    effect_ids = timeline._registry()[0]
    for i, item in enumerate(list(tl['tracks']['video'])):
        if effects:
            effect = effects[i % len(effects)]
            if effect in effect_ids:
                run({'op': 'set_effect', 'id': item['id'], 'effect': effect})
            else:
                skipped.append(f'effect "{effect}" unavailable')
        if i and transition['type'] != 'cut':
            seconds = min(float(transition['duration']), int(timeline.item_duration(item) * 500) / 1000)
            if transition['type'] in transitions and seconds >= 0.1:
                run({'op': 'set_transition', 'id': item['id'], 'type': transition['type'], 'duration': seconds})
            else:
                skipped.append(f'transition not applied to clip {i + 1}')

    meta = tl.get('meta') or {}
    fill = {'{hook}': values.get('hook') or meta.get('hook') or '',
            '{cta}': values.get('cta') or meta.get('cta') or (brand or {}).get('outro_cta') or '',
            '{brand}': values.get('brand') or (brand or {}).get('name') or ''}
    length = max((end for _, end in timeline.video_layout(tl)), default=0.0)
    for spec in t.get('text') or []:
        text = spec['text']
        missing = [k for k, v in fill.items() if k in text and not v]
        if missing:
            skipped.append(f'text needs a value for {", ".join(missing)}')
            continue
        for key, value in fill.items():
            text = text.replace(key, str(value))
        start = spec['start']
        if length and start >= length:  # keep outro text inside a shorter edit
            start = round(max(0.0, length - spec['duration']), 3)
        preset = spec['preset'] if spec['preset'] in text_presets else 'title'
        if len(text) > timeline.TEXT_LIMIT:
            skipped.append('text too long after filling placeholders')
            continue
        run({'op': 'add_text', 'text': text, 'start': start, 'duration': spec['duration'],
             'preset': preset, 'position': spec['position']})
    return {'template': t['id'], 'applied': applied, 'skipped': skipped, 'timeline': tl}
