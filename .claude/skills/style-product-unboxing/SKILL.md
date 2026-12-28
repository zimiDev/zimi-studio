---
name: style-product-unboxing
description: "Product Unboxing (Commerce) look for supplied footage. Use when the job style is product-unboxing."
---

# Product Unboxing
Family: Commerce. Direction: Sequence packaging, reveal, detail and practical use; preserve real reactions.
Opening: Tease the reveal.

## Render parameters
- Grade filter: `eq=contrast=1.05:saturation=1.1:brightness=0.01:gamma=1.0,colortemperature=temperature=5200`
- Framing: `fill` (letterbox background: blur)
- Pace: about 3 s per clip
- Accent: #F0B46D; font: Lato Heavy, bold, sentence case
- Text preset: `title-pop`
- Caption preset: `two-tone`, position lower
- Transition: `coverleft`, 0.35 s
- Effect rotation: `punch-in`, `zoom-in`, `flash-in`
- Overlay treatment: corners
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "product-unboxing"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, zoom-in, flash-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "coverleft", "duration": 0.35}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "title-pop"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "two-tone"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
