---
name: style-developer-build
description: "Developer Build Log (Technology) look for supplied footage. Use when the job style is developer-build."
---

# Developer Build Log
Family: Technology. Direction: Alternate terminal, UI and outcome; redact secrets and enlarge relevant code.
Opening: Show the finished feature first.

## Render parameters
- Grade filter: `eq=contrast=1.08:saturation=0.9:brightness=-0.01:gamma=1.0,colorbalance=rs=0:gs=0.03:bs=0.05:rm=0:gm=0.015:bm=0:rh=0:gh=0:bh=0`
- Framing: `fit` (letterbox background: dark)
- Pace: about 3 s per clip
- Accent: #62E4B9; font: DejaVu Sans Mono, bold, sentence case
- Text preset: `typewriter`
- Caption preset: `typewriter-caption`, position lower
- Transition: `slideleft`, 0.3 s
- Effect rotation: `none`, `punch-in`, `rgb-split`
- Overlay treatment: scanlines
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "developer-build"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, punch-in, rgb-split.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "slideleft", "duration": 0.3}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "typewriter"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "typewriter-caption"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
