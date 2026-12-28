---
name: style-offer-explainer
description: "Offer Explainer (Commerce) look for supplied footage. Use when the job style is offer-explainer."
---

# Offer Explainer
Family: Commerce. Direction: Show actual offer, qualification and CTA; verify all prices/dates.
Opening: Open with a clear offer.

## Render parameters
- Grade filter: `eq=contrast=1.1:saturation=1.22:brightness=0.01:gamma=1.0,colorbalance=rs=0:gs=0:bs=0:rm=0.02:gm=0:bm=0:rh=0:gh=0:bh=0`
- Framing: `fill` (letterbox background: tint)
- Pace: about 3 s per clip
- Accent: #FFC85F; font: Lato Black, bold, upper case
- Text preset: `price-tag-free`
- Caption preset: `emoji-free-impact`, position lower
- Transition: `slideup`, 0.35 s
- Effect rotation: `punch-in`, `pulse-zoom`, `shake-subtle`
- Overlay treatment: border
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "offer-explainer"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, pulse-zoom, shake-subtle.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "slideup", "duration": 0.35}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "price-tag-free"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "emoji-free-impact"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
