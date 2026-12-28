---
name: style-before-after
description: "Before / After (Commerce) look for supplied footage. Use when the job style is before-after."
---

# Before / After
Family: Commerce. Direction: Match framings, label both states, disclose material changes.
Opening: Show the contrast quickly.

## Render parameters
- Grade filter: `eq=contrast=1.06:saturation=1.05:brightness=0.0:gamma=1.0,vibrance=intensity=0.12`
- Framing: `fill` (letterbox background: dark)
- Pace: about 3 s per clip
- Accent: #6DE0B4; font: Lato Black, bold, upper case
- Text preset: `myth-fact-badge`
- Caption preset: `clean`, position lower
- Transition: `wipeleft`, 0.6 s
- Effect rotation: `none`, `zoom-in`
- Overlay treatment: topbar
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "before-after"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "wipeleft", "duration": 0.6}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "myth-fact-badge"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
