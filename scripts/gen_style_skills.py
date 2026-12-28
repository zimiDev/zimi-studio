#!/usr/bin/env python3
"""Regenerate .claude/skills/style-*/SKILL.md from the catalog and studio.presets.

Re-run after changing either:  python3 scripts/gen_style_skills.py [--check]
Without studio.presets a placeholder is written that says the render parameters are unknown.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio.catalog import STYLES  # noqa: E402

try:
    from studio.presets import STYLE_PRESETS  # noqa: E402
except ImportError:
    STYLE_PRESETS = {}


def params(p):
    if not p:
        return ('Render parameters are not available (studio/presets.py was missing when this file was generated). '
                'Call `mcp__zimi__list_styles` with this id and rerun `scripts/gen_style_skills.py`.')
    safe = p['safe_area']
    return '\n'.join([
        f"- Grade filter: `{p['grade']}`",
        f"- Framing: `{p['fit']}` (letterbox background: {p['background']})",
        f"- Pace: about {p['pace']:g} s per clip",
        f"- Accent: #{p['accent']}; font: {p['font_family']}, {p['font_weight']}, {p['case']} case",
        f"- Text preset: `{p['text_preset']}`",
        f"- Caption preset: `{p['caption_preset']}`, position {p['caption_position']}",
        "- Transition: hard cut" if p['transition'] == 'cut' else
        f"- Transition: `{p['transition']}`, {p['transition_duration']:g} s",
        f"- Effect rotation: {', '.join(f'`{x}`' for x in p['effects'])}",
        f"- Overlay treatment: {p['overlay']}",
        f"- Safe-area margins: top {safe['top']:.0%}, bottom {safe['bottom']:.0%}, sides {safe['side']:.0%}",
    ])


def apply_steps(sid, p):
    steps = [f'`mcp__zimi__set_project` `{{"style": "{sid}"}}` (the renderer takes grade, font, framing and overlay from the style).']
    if p:
        steps += [
            f"Cut to about {p['pace']:g} s per beat with `add_clip` / `trim_clip`, never through a word or action.",
            f"Per V1 clip in order, cycle `mcp__zimi__set_effect` through: {', '.join(p['effects'])}.",
            'Keep hard cuts.' if p['transition'] == 'cut' else
            f"From the second clip, `mcp__zimi__set_transition` `{{\"id\": CLIP, \"type\": \"{p['transition']}\", \"duration\": {p['transition_duration']:g}}}` (at most half the clip length).",
            f"Hook title: `mcp__zimi__add_text` `{{\"text\": HOOK, \"start\": 0, \"duration\": 2.5, \"preset\": \"{p['text_preset']}\"}}`.",
            f"With transcript consent only: `mcp__zimi__set_captions` with `\"style\": \"{p['caption_preset']}\"`.",
        ]
    return '\n'.join(f'{i}. {s}' for i, s in enumerate(steps, 1))


def render(style, preset):
    return f'''---
name: style-{style.id}
description: "{style.name} ({style.family}) look for supplied footage. Use when the job style is {style.id}."
---

# {style.name}
Family: {style.family}. Direction: {style.direction}
Opening: {style.hook}

## Render parameters
{params(preset)}

## Apply with MCP tools
{apply_steps(style.id, preset)}

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
'''


def main():
    check = '--check' in sys.argv
    stale = []
    for sid, style in STYLES.items():
        path = ROOT / '.claude' / 'skills' / f'style-{sid}' / 'SKILL.md'
        text = render(style, STYLE_PRESETS.get(sid))
        if check:
            if not path.is_file() or path.read_text(encoding='utf-8') != text:
                stale.append(sid)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
    if stale:
        print('Stale style skills:', ', '.join(stale))
        return 1
    print(f'{len(STYLES)} style skills {"up to date" if check else "written"} (presets: {len(STYLE_PRESETS)})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
