---
name: style-testimonial
description: "Customer Testimonial (Commerce) look for supplied footage. Use when the job style is testimonial."
---

# Customer Testimonial
Family: Commerce. Direction: Preserve consent and meaning; use a concrete result, not invented claims.
Opening: Start with a complete strong quote.

## Render parameters
- Grade filter: `eq=contrast=1.03:saturation=0.98:brightness=0.012:gamma=1.0,colorbalance=rs=0:gs=0:bs=0:rm=0.035:gm=0:bm=-0.025:rh=0:gh=0:bh=0`
- Framing: `fill` (letterbox background: blur)
- Pace: about 5 s per clip
- Accent: #F1D19A; font: Liberation Serif, bold, sentence case
- Text preset: `quote-card`
- Caption preset: `clean`, position lower
- Transition: `dissolve`, 0.6 s
- Effect rotation: `zoom-in`, `none`
- Overlay treatment: vignette
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "testimonial"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: zoom-in, none.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "dissolve", "duration": 0.6}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "quote-card"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
