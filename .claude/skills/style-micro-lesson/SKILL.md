---
name: style-micro-lesson
description: "Micro Lesson (Education) look for supplied footage. Use when the job style is micro-lesson."
---

# Micro Lesson
Family: Education. Direction: Teach one skill with an example and short recap.
Opening: Lead with a concrete mistake or tip.

## Render parameters
- Grade filter: `eq=contrast=1.05:saturation=1.08:brightness=0.02:gamma=1.0,colorbalance=rs=0:gs=0:bs=0:rm=0:gm=0:bm=0:rh=0:gh=0:bh=-0.04`
- Framing: `fit` (letterbox background: tint)
- Pace: about 3.5 s per clip
- Accent: #FFE07B; font: Lato Heavy, bold, sentence case
- Text preset: `highlight-box`
- Caption preset: `box-word`, position lower
- Transition: `slideup`, 0.3 s
- Effect rotation: `punch-in`, `none`
- Overlay treatment: sidebar
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "micro-lesson"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, none.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "slideup", "duration": 0.3}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "highlight-box"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "box-word"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
