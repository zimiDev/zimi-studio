---
name: style-tutorial-steps
description: "Step-by-step Tutorial (Education) look for supplied footage. Use when the job style is tutorial-steps."
---

# Step-by-step Tutorial
Family: Education. Direction: Number verifiable steps and show each action.
Opening: Present the final result.

## Render parameters
- Grade filter: `eq=contrast=1.02:saturation=1.0:brightness=0.02:gamma=1.0,colortemperature=temperature=6800`
- Framing: `fit` (letterbox background: tint)
- Pace: about 5 s per clip
- Accent: #9ADFFF; font: Ubuntu, bold, sentence case
- Text preset: `step-number`
- Caption preset: `clean`, position lower
- Transition: `coverright`, 0.4 s
- Effect rotation: `none`, `zoom-in`
- Overlay treatment: sidebar
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "tutorial-steps"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "coverright", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "step-number"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
