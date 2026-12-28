---
name: style-behind-scenes
description: "Behind the Scenes (Creator) look for supplied footage. Use when the job style is behind-scenes."
---

# Behind the Scenes
Family: Creator. Direction: Show authentic preparation, process and result; avoid staging claims.
Opening: Reveal what viewers usually miss.

## Render parameters
- Grade filter: `eq=contrast=1.0:saturation=0.85:brightness=0.02:gamma=1.0,curves=preset=increase_contrast`
- Framing: `fill` (letterbox background: dark)
- Pace: about 3.5 s per clip
- Accent: #80D4FF; font: DejaVu Sans Mono, bold, sentence case
- Text preset: `callout-arrow-free`
- Caption preset: `typewriter-caption`, position bottom
- Transition: hard cut
- Effect rotation: `shake-subtle`, `none`
- Overlay treatment: grain
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "behind-scenes"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: shake-subtle, none.
4. Keep hard cuts.
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "callout-arrow-free"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "typewriter-caption"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
