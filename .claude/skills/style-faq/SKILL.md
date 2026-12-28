---
name: style-faq
description: "FAQ Answer (Education) look for supplied footage. Use when the job style is faq."
---

# FAQ Answer
Family: Education. Direction: Show the question, give concise answer and evidence.
Opening: Display the real question.

## Render parameters
- Grade filter: `eq=contrast=1.04:saturation=0.96:brightness=0.01:gamma=1.0,colortemperature=temperature=7400`
- Framing: `fill` (letterbox background: tint)
- Pace: about 4 s per clip
- Accent: #80CFFF; font: Liberation Sans, bold, sentence case
- Text preset: `highlight-box`
- Caption preset: `clean`, position lower
- Transition: `wipedown`, 0.4 s
- Effect rotation: `none`, `zoom-in`
- Overlay treatment: border
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "faq"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "wipedown", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "highlight-box"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
