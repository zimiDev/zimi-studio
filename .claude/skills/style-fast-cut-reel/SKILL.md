---
name: style-fast-cut-reel
description: "Fast Cut Reel (Social) look for supplied footage. Use when the job style is fast-cut-reel."
---

# Fast Cut Reel
Family: Social. Direction: Short visual beats, legible captions, no gratuitous flashes.
Opening: Start with a compelling visual action.

## Render parameters
- Grade filter: `eq=contrast=1.14:saturation=1.22:brightness=0.0:gamma=1.0,vibrance=intensity=0.1,colortemperature=temperature=7100`
- Framing: `fill` (letterbox background: blur)
- Pace: about 1.8 s per clip
- Accent: #C1F477; font: Lato Black, bold, upper case
- Text preset: `headline-slam`
- Caption preset: `bold-pop`, position center
- Transition: hard cut
- Effect rotation: `punch-in`, `shake-subtle`, `whip-blur-in`, `push-out`
- Overlay treatment: none
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "fast-cut-reel"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 1.8 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, shake-subtle, whip-blur-in, push-out.
4. Keep hard cuts.
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "headline-slam"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "bold-pop"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
