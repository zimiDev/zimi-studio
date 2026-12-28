---
name: style-language-lesson
description: "Language Lesson (Education) look for supplied footage. Use when the job style is language-lesson."
---

# Language Lesson
Family: Education. Direction: Show accurate word, meaning, example and accessible captions.
Opening: Begin with the target phrase.

## Render parameters
- Grade filter: `eq=contrast=1.0:saturation=1.02:brightness=0.03:gamma=1.0,colortemperature=temperature=5700`
- Framing: `fit` (letterbox background: light)
- Pace: about 4 s per clip
- Accent: #F4D581; font: Noto Serif, bold, sentence case
- Text preset: `word-stagger`
- Caption preset: `two-tone`, position center
- Transition: `smoothup`, 0.4 s
- Effect rotation: `none`, `zoom-in`
- Overlay treatment: paper
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "language-lesson"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "smoothup", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "word-stagger"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "two-tone"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
