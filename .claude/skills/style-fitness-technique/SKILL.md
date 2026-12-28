---
name: style-fitness-technique
description: "Fitness Technique (Film) look for supplied footage. Use when the job style is fitness-technique."
---

# Fitness Technique
Family: Film. Direction: Show whole safe movement and neutral cues, avoid unsupported health claims.
Opening: Lead with the movement demonstrated.

## Render parameters
- Grade filter: `eq=contrast=1.08:saturation=0.95:brightness=0.0:gamma=1.0,colorbalance=rs=0:gs=0.015:bs=0:rm=0:gm=0.01:bm=0:rh=0:gh=0:bh=0`
- Framing: `fill` (letterbox background: dark)
- Pace: about 4 s per clip
- Accent: #83E3BD; font: Lato Black, bold, upper case
- Text preset: `step-number`
- Caption preset: `bold-pop`, position lower
- Transition: `wiperight`, 0.35 s
- Effect rotation: `none`, `zoom-in`, `freeze-hold-end`
- Overlay treatment: sidebar
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "fitness-technique"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in, freeze-hold-end.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "wiperight", "duration": 0.35}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "step-number"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "bold-pop"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
