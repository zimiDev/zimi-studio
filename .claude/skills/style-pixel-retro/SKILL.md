---
name: style-pixel-retro
description: "Pixel Retro (Motion) look for supplied footage. Use when the job style is pixel-retro."
---

# Pixel Retro
Family: Motion. Direction: Use original pixel-inspired graphics and simple color blocks.
Opening: Open with a bold pixel title.

## Render parameters
- Grade filter: `eq=contrast=1.15:saturation=1.35:brightness=0.0:gamma=1.0,colorbalance=rs=0.05:gs=0:bs=0.07:rm=0:gm=0:bm=0:rh=0:gh=-0.03:bh=0`
- Framing: `fit` (letterbox background: accent)
- Pace: about 2.5 s per clip
- Accent: #A4F58D; font: DejaVu Sans Mono, bold, sentence case
- Text preset: `price-tag-free`
- Caption preset: `box-word`, position lower
- Transition: `pixelize`, 0.4 s
- Effect rotation: `rgb-split`, `shake-subtle`
- Overlay treatment: scanlines
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "pixel-retro"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 2.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: rgb-split, shake-subtle.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "pixelize", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "price-tag-free"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "box-word"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
