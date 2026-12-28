---
name: style-travel-story
description: "Travel Story (Film) look for supplied footage. Use when the job style is travel-story."
---

# Travel Story
Family: Film. Direction: Use a place-based arc with real landmarks and natural ambience.
Opening: Open with the strongest location shot.

## Render parameters
- Grade filter: `eq=contrast=1.06:saturation=1.18:brightness=0.015:gamma=1.0,colortemperature=temperature=5100,vibrance=intensity=0.15`
- Framing: `fill` (letterbox background: blur)
- Pace: about 3.5 s per clip
- Accent: #FFC08E; font: DejaVu Serif, bold, sentence case
- Text preset: `title`
- Caption preset: `two-tone`, position lower
- Transition: `diagtl`, 0.5 s
- Effect rotation: `ken-burns`, `pan-left`, `light-leak-warm`
- Overlay treatment: vignette
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "travel-story"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: ken-burns, pan-left, light-leak-warm.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "diagtl", "duration": 0.5}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "title"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "two-tone"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
