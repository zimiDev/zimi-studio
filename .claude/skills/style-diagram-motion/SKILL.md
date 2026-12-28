---
name: style-diagram-motion
description: "Diagram Motion (Motion) look for supplied footage. Use when the job style is diagram-motion."
---

# Diagram Motion
Family: Motion. Direction: Explain relationships with arrows and labels; avoid false data.
Opening: Show the system overview.

## Render parameters
- Grade filter: `eq=contrast=1.0:saturation=0.8:brightness=0.04:gamma=1.0`
- Framing: `fit` (letterbox background: light)
- Pace: about 4 s per clip
- Accent: #6BE2D2; font: Noto Sans, bold, sentence case
- Text preset: `callout-arrow-free`
- Caption preset: `box-word`, position bottom
- Transition: `circleopen`, 0.45 s
- Effect rotation: `none`, `zoom-in`
- Overlay treatment: grid
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "diagram-motion"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "circleopen", "duration": 0.45}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "callout-arrow-free"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "box-word"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
