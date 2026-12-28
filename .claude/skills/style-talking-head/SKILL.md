---
name: style-talking-head
description: "Talking Head (Creator) look for supplied footage. Use when the job style is talking-head."
---

# Talking Head
Family: Creator. Direction: Keep natural breathing and sentence integrity; cut only genuine dead air.
Opening: Use a strong spoken sentence.

## Render parameters
- Grade filter: `eq=contrast=1.03:saturation=1.02:brightness=0.0:gamma=1.0,colorbalance=rs=0:gs=0:bs=0:rm=0.015:gm=0:bm=-0.01:rh=0:gh=0:bh=0`
- Framing: `fill` (letterbox background: blur)
- Pace: about 4 s per clip
- Accent: #F4E27D; font: Lato Heavy, bold, sentence case
- Text preset: `lower-third`
- Caption preset: `karaoke`, position lower
- Transition: hard cut
- Effect rotation: `none`, `punch-in`, `none`, `zoom-in`
- Overlay treatment: none
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "talking-head"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, punch-in, none, zoom-in.
4. Keep hard cuts.
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "lower-third"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "karaoke"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
