---
name: style-lofi-authentic
description: "Lo-fi Authentic (Social) look for supplied footage. Use when the job style is lofi-authentic."
---

# Lo-fi Authentic
Family: Social. Direction: Keep casual framing and original voice, avoid overprocessing.
Opening: Use a natural opening moment.

## Render parameters
- Grade filter: `eq=contrast=0.94:saturation=0.82:brightness=0.025:gamma=1.0,curves=preset=vintage,colorbalance=rs=0:gs=0.03:bs=0:rm=0:gm=0:bm=0:rh=0:gh=0:bh=0`
- Framing: `fill` (letterbox background: blur)
- Pace: about 4 s per clip
- Accent: #F6DFA8; font: DejaVu Sans Mono, bold, sentence case
- Text preset: `typewriter`
- Caption preset: `minimal-lower`, position center
- Transition: hard cut
- Effect rotation: `film-grain`, `none`, `soft-focus`
- Overlay treatment: grain
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "lofi-authentic"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: film-grain, none, soft-focus.
4. Keep hard cuts.
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "typewriter"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "minimal-lower"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
