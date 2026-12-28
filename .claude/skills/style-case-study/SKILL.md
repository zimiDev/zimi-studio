---
name: style-case-study
description: "Case Study (Business) look for supplied footage. Use when the job style is case-study."
---

# Case Study
Family: Business. Direction: Use verified metrics, baseline, intervention and result.
Opening: Lead with a supported outcome.

## Render parameters
- Grade filter: `eq=contrast=1.03:saturation=0.86:brightness=0.02:gamma=1.0,colortemperature=temperature=6900`
- Framing: `fit` (letterbox background: light)
- Pace: about 5 s per clip
- Accent: #80DBB1; font: Lato, bold, sentence case
- Text preset: `step-number`
- Caption preset: `clean`, position bottom
- Transition: `revealleft`, 0.45 s
- Effect rotation: `none`, `zoom-in`
- Overlay treatment: sidebar
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "case-study"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "revealleft", "duration": 0.45}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "step-number"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
