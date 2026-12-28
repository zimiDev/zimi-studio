---
name: style-editorial-magazine
description: "Editorial Magazine (Motion) look for supplied footage. Use when the job style is editorial-magazine."
---

# Editorial Magazine
Family: Motion. Direction: Use grid-led compositions, short headlines and tactile imagery.
Opening: Start on the strongest image.

## Render parameters
- Grade filter: `eq=contrast=1.06:saturation=0.72:brightness=0.025:gamma=1.0,curves=preset=increase_contrast,colortemperature=temperature=6100`
- Framing: `fit` (letterbox background: light)
- Pace: about 4 s per clip
- Accent: #F2CBA6; font: Liberation Serif, bold, sentence case
- Text preset: `kicker-label`
- Caption preset: `minimal-lower`, position bottom
- Transition: `revealright`, 0.55 s
- Effect rotation: `framed`, `ken-burns`
- Overlay treatment: magazine
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "editorial-magazine"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: framed, ken-burns.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "revealright", "duration": 0.55}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "kicker-label"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "minimal-lower"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
