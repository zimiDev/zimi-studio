---
name: style-podcast-highlights
description: "Podcast Highlights (Creator) look for supplied footage. Use when the job style is podcast-highlights."
---

# Podcast Highlights
Family: Creator. Direction: Keep speaker context and coherent sentences; use alternate angle if supplied.
Opening: Open with a self-contained insight.

## Render parameters
- Grade filter: `eq=contrast=1.06:saturation=0.92:brightness=-0.015:gamma=1.0,colortemperature=temperature=5000`
- Framing: `fill` (letterbox background: dark)
- Pace: about 5 s per clip
- Accent: #FFC18F; font: Ubuntu, bold, sentence case
- Text preset: `kicker-label`
- Caption preset: `box-word`, position center
- Transition: `fade`, 0.4 s
- Effect rotation: `zoom-in`, `none`, `ken-burns`
- Overlay treatment: vignette
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "podcast-highlights"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: zoom-in, none, ken-burns.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "fade", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "kicker-label"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "box-word"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
