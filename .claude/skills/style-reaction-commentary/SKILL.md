---
name: style-reaction-commentary
description: "Reaction Commentary (Social) look for supplied footage. Use when the job style is reaction-commentary."
---

# Reaction Commentary
Family: Social. Direction: Use authorized footage and clearly distinguish commentary; do not fake reactions.
Opening: Lead with the actual reaction.

## Render parameters
- Grade filter: `eq=contrast=1.06:saturation=1.08:brightness=0.012:gamma=1.0,colortemperature=temperature=6000`
- Framing: `fill` (letterbox background: dark)
- Pace: about 4 s per clip
- Accent: #F8C68B; font: Lato Heavy, bold, sentence case
- Text preset: `highlight-box`
- Caption preset: `outline-heavy`, position center
- Transition: `slidedown`, 0.25 s
- Effect rotation: `punch-in`, `none`
- Overlay treatment: frame
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "reaction-commentary"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, none.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "slidedown", "duration": 0.25}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "highlight-box"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "outline-heavy"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
