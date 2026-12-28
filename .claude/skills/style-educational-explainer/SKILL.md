---
name: style-educational-explainer
description: "Educational Explainer (Education) look for supplied footage. Use when the job style is educational-explainer."
---

# Educational Explainer
Family: Education. Direction: Use one concept per beat and verified examples; make labels legible.
Opening: Ask the learning question.

## Render parameters
- Grade filter: `eq=contrast=1.02:saturation=1.03:brightness=0.03:gamma=1.0`
- Framing: `fit` (letterbox background: tint)
- Pace: about 4 s per clip
- Accent: #6DDBD1; font: Noto Sans, bold, sentence case
- Text preset: `step-number`
- Caption preset: `box-word`, position lower
- Transition: `wipeup`, 0.4 s
- Effect rotation: `none`, `zoom-in`
- Overlay treatment: topbar
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "educational-explainer"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "wipeup", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "step-number"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "box-word"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
