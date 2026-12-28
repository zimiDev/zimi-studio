---
name: style-course-promo
description: "Course Promo (Business) look for supplied footage. Use when the job style is course-promo."
---

# Course Promo
Family: Business. Direction: Show genuine classes and learning outcomes; verify dates and offers.
Opening: Lead with the learner's goal.

## Render parameters
- Grade filter: `eq=contrast=1.1:saturation=1.15:brightness=0.015:gamma=1.0,colorbalance=rs=0.02:gs=0:bs=0.05:rm=0:gm=0:bm=0:rh=0.03:gh=0:bh=0`
- Framing: `fill` (letterbox background: accent)
- Pace: about 3.5 s per clip
- Accent: #FFCE7F; font: Lato Black, bold, upper case
- Text preset: `cta-button`
- Caption preset: `karaoke`, position lower
- Transition: `circleopen`, 0.4 s
- Effect rotation: `punch-in`, `zoom-in`
- Overlay treatment: topbar
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "course-promo"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "circleopen", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "cta-button"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "karaoke"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
