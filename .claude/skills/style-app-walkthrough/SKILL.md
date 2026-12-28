---
name: style-app-walkthrough
description: "App Walkthrough (Technology) look for supplied footage. Use when the job style is app-walkthrough."
---

# App Walkthrough
Family: Technology. Direction: Keep controls legible, focus on one interaction per beat.
Opening: State the problem solved.

## Render parameters
- Grade filter: `eq=contrast=1.02:saturation=1.0:brightness=0.02:gamma=1.0,vibrance=intensity=0.08`
- Framing: `fit` (letterbox background: tint)
- Pace: about 4 s per clip
- Accent: #8FB9FF; font: Ubuntu, bold, sentence case
- Text preset: `callout-arrow-free`
- Caption preset: `clean`, position lower
- Transition: `smoothup`, 0.4 s
- Effect rotation: `none`, `zoom-in`
- Overlay treatment: frame
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "app-walkthrough"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "smoothup", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "callout-arrow-free"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
