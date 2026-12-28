---
name: style-logo-reveal
description: "Logo Reveal (Motion) look for supplied footage. Use when the job style is logo-reveal."
---

# Logo Reveal
Family: Motion. Direction: Use user-provided logo and simple scale or opacity animation.
Opening: Start with an abstract brand cue.

## Render parameters
- Grade filter: `eq=contrast=1.12:saturation=0.75:brightness=-0.05:gamma=1.0,colorbalance=rs=0:gs=0:bs=0:rm=0:gm=0.025:bm=0.035:rh=0:gh=0:bh=0`
- Framing: `fit` (letterbox background: dark)
- Pace: about 2.8 s per clip
- Accent: #65E5D5; font: Lato Black, bold, upper case
- Text preset: `end-card`
- Caption preset: `minimal-lower`, position bottom
- Transition: `circleclose`, 0.7 s
- Effect rotation: `focus-pull`, `glow-bloom`, `zoom-in`
- Overlay treatment: vignette
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "logo-reveal"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 2.8 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: focus-pull, glow-bloom, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "circleclose", "duration": 0.7}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "end-card"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "minimal-lower"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
