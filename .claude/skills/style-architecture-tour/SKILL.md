---
name: style-architecture-tour
description: "Architecture Tour (Lifestyle) look for supplied footage. Use when the job style is architecture-tour."
---

# Architecture Tour
Family: Lifestyle. Direction: Move from exterior to interior; use wide compositions.
Opening: Begin with a striking feature.

## Render parameters
- Grade filter: `eq=contrast=1.1:saturation=0.82:brightness=0.0:gamma=1.0,colortemperature=temperature=7600,unsharp=5:5:0.5`
- Framing: `fit` (letterbox background: light)
- Pace: about 5 s per clip
- Accent: #C9DDF0; font: Liberation Sans, bold, sentence case
- Text preset: `lower-third`
- Caption preset: `minimal-lower`, position bottom
- Transition: `slideleft`, 0.6 s
- Effect rotation: `pan-left`, `pan-right`
- Overlay treatment: border-thin
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "architecture-tour"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: pan-left, pan-right.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "slideleft", "duration": 0.6}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "lower-third"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "minimal-lower"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
