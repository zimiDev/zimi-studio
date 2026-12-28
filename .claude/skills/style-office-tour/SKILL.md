---
name: style-office-tour
description: "Office Tour (Business) look for supplied footage. Use when the job style is office-tour."
---

# Office Tour
Family: Business. Direction: Sequence real spaces without showing private information.
Opening: Start with the most useful space.

## Render parameters
- Grade filter: `eq=contrast=1.0:saturation=0.98:brightness=0.035:gamma=1.0,colortemperature=temperature=6300`
- Framing: `fill` (letterbox background: light)
- Pace: about 4 s per clip
- Accent: #83D9E6; font: Noto Sans, bold, sentence case
- Text preset: `kicker-label`
- Caption preset: `clean`, position bottom
- Transition: `slideright`, 0.5 s
- Effect rotation: `pan-right`, `zoom-in`
- Overlay treatment: frame
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "office-tour"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: pan-right, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "slideright", "duration": 0.5}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "kicker-label"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
