---
name: style-recruitment
description: "Recruitment Reel (Business) look for supplied footage. Use when the job style is recruitment."
---

# Recruitment Reel
Family: Business. Direction: Describe actual role, team and application process.
Opening: Open with what the role does.

## Render parameters
- Grade filter: `eq=contrast=1.04:saturation=1.1:brightness=0.025:gamma=1.0,colorbalance=rs=0:gs=0:bs=0:rm=0:gm=0:bm=0.02:rh=0.015:gh=0:bh=0`
- Framing: `fill` (letterbox background: blur)
- Pace: about 4 s per clip
- Accent: #8FB8FF; font: Lato Heavy, bold, sentence case
- Text preset: `cta-button`
- Caption preset: `box-word`, position lower
- Transition: `smoothdown`, 0.4 s
- Effect rotation: `none`, `pan-left`
- Overlay treatment: glass
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "recruitment"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, pan-left.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "smoothdown", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "cta-button"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "box-word"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
