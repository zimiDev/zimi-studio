---
name: style-recipe-quick
description: "Quick Recipe (Lifestyle) look for supplied footage. Use when the job style is recipe-quick."
---

# Quick Recipe
Family: Lifestyle. Direction: Keep ingredients and measurements correct; use supplied footage.
Opening: Lead with the finished result.

## Render parameters
- Grade filter: `eq=contrast=1.04:saturation=1.18:brightness=0.035:gamma=1.0,colortemperature=temperature=5400`
- Framing: `fill` (letterbox background: tint)
- Pace: about 3 s per clip
- Accent: #F5D278; font: Ubuntu, bold, sentence case
- Text preset: `price-tag-free`
- Caption preset: `box-word`, position lower
- Transition: `squeezeh`, 0.3 s
- Effect rotation: `punch-in`, `none`
- Overlay treatment: border
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "recipe-quick"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, none.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "squeezeh", "duration": 0.3}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "price-tag-free"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "box-word"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
