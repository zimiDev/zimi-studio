---
name: style-day-in-life
description: "Day in the Life (Creator) look for supplied footage. Use when the job style is day-in-life."
---

# Day in the Life
Family: Creator. Direction: Chronological montage with time/location only if verified.
Opening: Open with a memorable moment.

## Render parameters
- Grade filter: `eq=contrast=1.0:saturation=1.05:brightness=0.025:gamma=1.0,colortemperature=temperature=5500,curves=preset=lighter`
- Framing: `fill` (letterbox background: blur)
- Pace: about 3 s per clip
- Accent: #FFCF8C; font: Ubuntu, bold, sentence case
- Text preset: `kicker-label`
- Caption preset: `clean`, position bottom
- Transition: `smoothright`, 0.35 s
- Effect rotation: `pan-right`, `none`, `pan-left`
- Overlay treatment: corners
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "day-in-life"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: pan-right, none, pan-left.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "smoothright", "duration": 0.35}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "kicker-label"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
