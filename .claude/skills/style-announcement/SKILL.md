---
name: style-announcement
description: "Announcement (Business) look for supplied footage. Use when the job style is announcement."
---

# Announcement
Family: Business. Direction: Include verified what, when, where and next step.
Opening: State the news immediately.

## Render parameters
- Grade filter: `eq=contrast=1.08:saturation=1.1:brightness=0.0:gamma=1.0,colorbalance=rs=0:gs=0:bs=0:rm=0:gm=0.02:bm=0:rh=0:gh=0.015:bh=0`
- Framing: `fit` (letterbox background: accent)
- Pace: about 3 s per clip
- Accent: #7BE9D3; font: Lato Black, bold, upper case
- Text preset: `end-card`
- Caption preset: `bold-pop`, position lower
- Transition: `zimi-iris`, 0.5 s
- Effect rotation: `punch-in`, `pulse-zoom`
- Overlay treatment: border
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "announcement"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, pulse-zoom.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "zimi-iris", "duration": 0.5}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "end-card"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "bold-pop"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
