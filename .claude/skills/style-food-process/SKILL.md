---
name: style-food-process
description: "Food Process (Lifestyle) look for supplied footage. Use when the job style is food-process."
---

# Food Process
Family: Lifestyle. Direction: Sequence ingredients, actions and finished dish.
Opening: Show the finished food.

## Render parameters
- Grade filter: `eq=contrast=1.05:saturation=1.22:brightness=0.02:gamma=1.0,colortemperature=temperature=4900`
- Framing: `fill` (letterbox background: blur)
- Pace: about 3 s per clip
- Accent: #FFB775; font: Lato Heavy, bold, sentence case
- Text preset: `step-number`
- Caption preset: `two-tone`, position lower
- Transition: `smoothleft`, 0.35 s
- Effect rotation: `zoom-in`, `punch-in`
- Overlay treatment: vignette
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "food-process"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: zoom-in, punch-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "smoothleft", "duration": 0.35}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "step-number"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "two-tone"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
