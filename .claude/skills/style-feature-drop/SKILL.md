---
name: style-feature-drop
description: "Feature Drop (Technology) look for supplied footage. Use when the job style is feature-drop."
---

# Feature Drop
Family: Technology. Direction: Start with feature name, demonstrate it with actual evidence, finish with availability.
Opening: Lead with the new capability.

## Render parameters
- Grade filter: `eq=contrast=1.1:saturation=1.2:brightness=0.0:gamma=1.0,vibrance=intensity=0.2`
- Framing: `fit` (letterbox background: blur)
- Pace: about 2.5 s per clip
- Accent: #F2C76A; font: Lato Black, bold, upper case
- Text preset: `headline-slam`
- Caption preset: `bold-pop`, position lower
- Transition: `zoomin`, 0.3 s
- Effect rotation: `punch-in`, `pulse-zoom`, `flash-in`
- Overlay treatment: corners
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "feature-drop"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 2.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, pulse-zoom, flash-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "zoomin", "duration": 0.3}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "headline-slam"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "bold-pop"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
