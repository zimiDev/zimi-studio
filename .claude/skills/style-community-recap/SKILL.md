---
name: style-community-recap
description: "Community Recap (Lifestyle) look for supplied footage. Use when the job style is community-recap."
---

# Community Recap
Family: Lifestyle. Direction: Show authentic people and participation, no invented metrics.
Opening: Open with real community energy.

## Render parameters
- Grade filter: `eq=contrast=1.02:saturation=1.08:brightness=0.02:gamma=1.0,colortemperature=temperature=5300`
- Framing: `fill` (letterbox background: blur)
- Pace: about 3.5 s per clip
- Accent: #FFD1A0; font: Noto Sans, bold, sentence case
- Text preset: `word-stagger`
- Caption preset: `karaoke`, position lower
- Transition: `dissolve`, 0.45 s
- Effect rotation: `zoom-in`, `pan-right`, `light-leak-warm`
- Overlay treatment: frame
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "community-recap"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: zoom-in, pan-right, light-leak-warm.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "dissolve", "duration": 0.45}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "word-stagger"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "karaoke"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
