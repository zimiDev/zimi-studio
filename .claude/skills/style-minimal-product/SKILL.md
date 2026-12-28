---
name: style-minimal-product
description: "Minimal Product (Brand) look for supplied footage. Use when the job style is minimal-product."
---

# Minimal Product
Family: Brand. Direction: Use negative space, one message per shot and restrained movement.
Opening: Use a bold product close-up.

## Render parameters
- Grade filter: `eq=contrast=1.02:saturation=0.9:brightness=0.035:gamma=1.05`
- Framing: `fill` (letterbox background: light)
- Pace: about 4 s per clip
- Accent: #D8DCE6; font: Lato, bold, sentence case
- Text preset: `title`
- Caption preset: `minimal-lower`, position bottom
- Transition: `dissolve`, 0.5 s
- Effect rotation: `zoom-in`, `none`, `push-out`
- Overlay treatment: border-thin
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "minimal-product"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: zoom-in, none, push-out.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "dissolve", "duration": 0.5}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "title"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "minimal-lower"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
