---
name: style-comic-panels
description: "Comic Panels (Motion) look for supplied footage. Use when the job style is comic-panels."
---

# Comic Panels
Family: Motion. Direction: Use original illustrated panels and readable speech bubbles.
Opening: Start with a clear panel reveal.

## Render parameters
- Grade filter: `eq=contrast=1.3:saturation=1.35:brightness=0.015:gamma=1.0,unsharp=5:5:0.9`
- Framing: `fit` (letterbox background: accent)
- Pace: about 3 s per clip
- Accent: #FFC76F; font: Lato Heavy, bold, sentence case
- Text preset: `title-pop`
- Caption preset: `outline-heavy`, position lower
- Transition: `hlslice`, 0.35 s
- Effect rotation: `punch-in`, `framed`
- Overlay treatment: halftone
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "comic-panels"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, framed.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "hlslice", "duration": 0.35}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "title-pop"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "outline-heavy"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
