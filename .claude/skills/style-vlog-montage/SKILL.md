---
name: style-vlog-montage
description: "Vlog Montage (Creator) look for supplied footage. Use when the job style is vlog-montage."
---

# Vlog Montage
Family: Creator. Direction: Alternate detail and wide shots; preserve original ambient audio.
Opening: Lead with a visually strong moment.

## Render parameters
- Grade filter: `eq=contrast=1.08:saturation=1.25:brightness=0.01:gamma=1.0,vibrance=intensity=0.18`
- Framing: `fill` (letterbox background: blur)
- Pace: about 2.5 s per clip
- Accent: #E5ADFF; font: Lato Heavy, bold, sentence case
- Text preset: `title-pop`
- Caption preset: `bold-pop`, position center
- Transition: `slideright`, 0.3 s
- Effect rotation: `punch-in`, `pan-left`, `whip-blur-in`
- Overlay treatment: none
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "vlog-montage"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 2.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, pan-left, whip-blur-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "slideright", "duration": 0.3}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "title-pop"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "bold-pop"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
