---
name: style-news-brief
description: "News Brief (Social) look for supplied footage. Use when the job style is news-brief."
---

# News Brief
Family: Social. Direction: Timestamp sources and distinguish fact from speculation.
Opening: Lead with the documented news.

## Render parameters
- Grade filter: `eq=contrast=1.08:saturation=0.88:brightness=0.0:gamma=1.0,colortemperature=temperature=7200`
- Framing: `fit` (letterbox background: dark)
- Pace: about 4 s per clip
- Accent: #9DC6FF; font: Liberation Sans, bold, sentence case
- Text preset: `lower-third`
- Caption preset: `typewriter-caption`, position bottom
- Transition: `wipeleft`, 0.35 s
- Effect rotation: `none`, `zoom-in`
- Overlay treatment: ticker
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "news-brief"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "wipeleft", "duration": 0.35}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "lower-third"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "typewriter-caption"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
