---
name: style-kinetic-type
description: "Kinetic Typography (Motion) look for supplied footage. Use when the job style is kinetic-type."
---

# Kinetic Typography
Family: Motion. Direction: Animate only meaningful words, preserve legibility and safe margins.
Opening: Start with one powerful phrase.

## Render parameters
- Grade filter: `eq=contrast=1.18:saturation=1.3:brightness=-0.05:gamma=1.0,vibrance=intensity=0.2`
- Framing: `fill` (letterbox background: dark)
- Pace: about 2 s per clip
- Accent: #F7D86A; font: Lato Black, bold, upper case
- Text preset: `outline-big`
- Caption preset: `emoji-free-impact`, position center
- Transition: `pixelize`, 0.25 s
- Effect rotation: `pulse-zoom`, `punch-in`, `rgb-split`
- Overlay treatment: none
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "kinetic-type"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 2 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: pulse-zoom, punch-in, rgb-split.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "pixelize", "duration": 0.25}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "outline-big"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "emoji-free-impact"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
