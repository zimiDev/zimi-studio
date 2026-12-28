---
name: style-fashion-lookbook
description: "Fashion Lookbook (Lifestyle) look for supplied footage. Use when the job style is fashion-lookbook."
---

# Fashion Lookbook
Family: Lifestyle. Direction: Sequence full outfit and detail; preserve natural colors.
Opening: Open with the signature look.

## Render parameters
- Grade filter: `eq=contrast=1.04:saturation=0.92:brightness=0.03:gamma=1.0,curves=preset=lighter,colorbalance=rs=0:gs=0:bs=0:rm=0:gm=0:bm=0:rh=0.02:gh=0:bh=0.02`
- Framing: `fill` (letterbox background: light)
- Pace: about 3.5 s per clip
- Accent: #DDBBFF; font: Lato, bold, sentence case
- Text preset: `outline-big`
- Caption preset: `minimal-lower`, position bottom
- Transition: `wipeleft`, 0.5 s
- Effect rotation: `push-out`, `ken-burns`, `framed`
- Overlay treatment: border-thin
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "fashion-lookbook"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: push-out, ken-burns, framed.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "wipeleft", "duration": 0.5}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "outline-big"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "minimal-lower"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
