---
name: style-myth-vs-fact
description: "Myth vs Fact (Education) look for supplied footage. Use when the job style is myth-vs-fact."
---

# Myth vs Fact
Family: Education. Direction: Distinguish evidence from speculation; do not invent statistics.
Opening: Start with a common misconception.

## Render parameters
- Grade filter: `eq=contrast=1.09:saturation=1.0:brightness=0.0:gamma=1.0,colorbalance=rs=0:gs=0:bs=0.03:rm=0:gm=0.02:bm=0:rh=0:gh=0:bh=0`
- Framing: `fit` (letterbox background: dark)
- Pace: about 3 s per clip
- Accent: #7AE1B6; font: Lato Black, bold, upper case
- Text preset: `myth-fact-badge`
- Caption preset: `karaoke`, position lower
- Transition: `zimi-shutter`, 0.45 s
- Effect rotation: `punch-in`, `desaturate`, `flash-in`
- Overlay treatment: topbar
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "myth-vs-fact"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, desaturate, flash-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "zimi-shutter", "duration": 0.45}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "myth-fact-badge"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "karaoke"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
