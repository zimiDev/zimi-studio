---
name: style-cinematic-launch
description: "Cinematic Launch (Brand) look for supplied footage. Use when the job style is cinematic-launch."
---

# Cinematic Launch
Family: Brand. Direction: Reveal the product with deliberate compositions, contrast, then a clear benefit.
Opening: Open on the strongest reveal.

## Render parameters
- Grade filter: `eq=contrast=1.12:saturation=0.86:brightness=-0.02:gamma=1.0,colorbalance=rs=0:gs=0:bs=0.06:rm=0:gm=0:bm=0:rh=0.04:gh=0:bh=-0.03`
- Framing: `fill` (letterbox background: blur)
- Pace: about 3.5 s per clip
- Accent: #46D6D3; font: Lato Black, bold, upper case
- Text preset: `title`
- Caption preset: `minimal-lower`, position bottom
- Transition: `fadeblack`, 0.6 s
- Effect rotation: `ken-burns`, `light-leak-warm`, `push-out`
- Overlay treatment: letterbox
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "cinematic-launch"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: ken-burns, light-leak-warm, push-out.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "fadeblack", "duration": 0.6}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "title"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "minimal-lower"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
