---
name: style-premium-luxury
description: "Premium Luxury (Brand) look for supplied footage. Use when the job style is premium-luxury."
---

# Premium Luxury
Family: Brand. Direction: Slow detail shots, tactile textures, restrained captions.
Opening: Show texture or craftsmanship.

## Render parameters
- Grade filter: `eq=contrast=1.08:saturation=0.78:brightness=-0.025:gamma=1.0,colortemperature=temperature=5600,curves=preset=medium_contrast`
- Framing: `fill` (letterbox background: dark)
- Pace: about 5 s per clip
- Accent: #C7A97A; font: Noto Serif, bold, sentence case
- Text preset: `quote-card`
- Caption preset: `minimal-lower`, position bottom
- Transition: `fade`, 0.8 s
- Effect rotation: `ken-burns`, `focus-pull`
- Overlay treatment: vignette
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "premium-luxury"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: ken-burns, focus-pull.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "fade", "duration": 0.8}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "quote-card"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "minimal-lower"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
