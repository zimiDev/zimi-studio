---
name: style-event-recap
description: "Event Recap (Lifestyle) look for supplied footage. Use when the job style is event-recap."
---

# Event Recap
Family: Lifestyle. Direction: Show setting, key moments and participants with permission.
Opening: Start with a strong event moment.

## Render parameters
- Grade filter: `eq=contrast=1.1:saturation=1.2:brightness=0.0:gamma=1.0,colorbalance=rs=0:gs=0:bs=0.04:rm=0.03:gm=0:bm=0:rh=0:gh=0:bh=0`
- Framing: `fill` (letterbox background: blur)
- Pace: about 2.8 s per clip
- Accent: #FFD17C; font: Lato Black, bold, upper case
- Text preset: `title-pop`
- Caption preset: `bold-pop`, position lower
- Transition: `fadewhite`, 0.3 s
- Effect rotation: `punch-in`, `whip-blur-in`, `flash-in`
- Overlay treatment: corners
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "event-recap"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 2.8 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, whip-blur-in, flash-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "fadewhite", "duration": 0.3}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "title-pop"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "bold-pop"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
