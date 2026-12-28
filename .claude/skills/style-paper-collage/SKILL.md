---
name: style-paper-collage
description: "Paper Collage (Motion) look for supplied footage. Use when the job style is paper-collage."
---

# Paper Collage
Family: Motion. Direction: Use original or licensed cutouts, layer depth and tactile transitions.
Opening: Open with an unexpected collage.

## Render parameters
- Grade filter: `eq=contrast=0.98:saturation=0.9:brightness=0.03:gamma=1.0,curves=preset=vintage`
- Framing: `fit` (letterbox background: light)
- Pace: about 3 s per clip
- Accent: #E6C585; font: DejaVu Serif, bold, sentence case
- Text preset: `highlight-box`
- Caption preset: `typewriter-caption`, position lower
- Transition: `squeezev`, 0.35 s
- Effect rotation: `framed`, `shake-subtle`
- Overlay treatment: paper
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "paper-collage"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: framed, shake-subtle.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "squeezev", "duration": 0.35}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "highlight-box"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "typewriter-caption"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
