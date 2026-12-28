---
name: style-ugc-review
description: "UGC Review (Commerce) look for supplied footage. Use when the job style is ugc-review."
---

# UGC Review
Family: Commerce. Direction: Keep authentic voice, imperfections and evidence; disclose sponsorship.
Opening: Lead with the honest verdict.

## Render parameters
- Grade filter: `eq=contrast=1.02:saturation=1.04:brightness=0.02:gamma=1.0,colortemperature=temperature=5800,vibrance=intensity=0.1`
- Framing: `fill` (letterbox background: blur)
- Pace: about 3.5 s per clip
- Accent: #F7C86C; font: Noto Sans, bold, sentence case
- Text preset: `highlight-box`
- Caption preset: `karaoke`, position center
- Transition: hard cut
- Effect rotation: `none`, `punch-in`
- Overlay treatment: grain
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "ugc-review"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, punch-in.
4. Keep hard cuts.
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "highlight-box"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "karaoke"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
