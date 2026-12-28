---
name: style-glass-interface
description: "Glass Interface (Motion) look for supplied footage. Use when the job style is glass-interface."
---

# Glass Interface
Family: Motion. Direction: Use restrained translucent shapes and high contrast text.
Opening: Show the main object against clean depth.

## Render parameters
- Grade filter: `eq=contrast=1.02:saturation=0.96:brightness=0.025:gamma=1.0,colortemperature=temperature=8200`
- Framing: `fit` (letterbox background: blur)
- Pace: about 3.5 s per clip
- Accent: #94D9FF; font: Lato, bold, sentence case
- Text preset: `lower-third`
- Caption preset: `clean`, position lower
- Transition: `hblur`, 0.5 s
- Effect rotation: `glow-bloom`, `parallax-drift`
- Overlay treatment: glass
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "glass-interface"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: glow-bloom, parallax-drift.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "hblur", "duration": 0.5}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "lower-third"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
