---
name: style-saas-demo
description: "SaaS Product Demo (Technology) look for supplied footage. Use when the job style is saas-demo."
---

# SaaS Product Demo
Family: Technology. Direction: Use actual product footage, feature labels and a proof screen; avoid fictitious UI.
Opening: Show the result before the workflow.

## Render parameters
- Grade filter: `eq=contrast=1.03:saturation=1.02:brightness=0.01:gamma=1.0,colortemperature=temperature=7000`
- Framing: `fit` (letterbox background: tint)
- Pace: about 4 s per clip
- Accent: #7AB6FF; font: Lato, bold, sentence case
- Text preset: `kicker-label`
- Caption preset: `clean`, position lower
- Transition: `smoothleft`, 0.4 s
- Effect rotation: `none`, `zoom-in`, `pan-right`
- Overlay treatment: topbar
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "saas-demo"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, zoom-in, pan-right.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "smoothleft", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "kicker-label"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
