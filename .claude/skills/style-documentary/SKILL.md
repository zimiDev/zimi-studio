---
name: style-documentary
description: "Mini Documentary (Film) look for supplied footage. Use when the job style is documentary."
---

# Mini Documentary
Family: Film. Direction: Build a factual arc, preserve quotes and contextualize footage.
Opening: Start with a real moment of tension.

## Render parameters
- Grade filter: `eq=contrast=1.07:saturation=0.7:brightness=-0.01:gamma=1.0,colorbalance=rs=-0.02:gs=0:bs=0.03:rm=0:gm=0:bm=0:rh=0.04:gh=0:bh=-0.04`
- Framing: `fill` (letterbox background: dark)
- Pace: about 5.5 s per clip
- Accent: #E7CDA6; font: Noto Serif, bold, sentence case
- Text preset: `lower-third`
- Caption preset: `clean`, position bottom
- Transition: `fade`, 0.7 s
- Effect rotation: `ken-burns`, `none`
- Overlay treatment: grain
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "documentary"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 5.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: ken-burns, none.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "fade", "duration": 0.7}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "lower-third"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "clean"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
