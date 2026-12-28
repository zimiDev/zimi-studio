---
name: style-podcast-intro
description: "Podcast Intro (Creator) look for supplied footage. Use when the job style is podcast-intro."
---

# Podcast Intro
Family: Creator. Direction: Build a brief thematic teaser from real excerpts; do not misquote.
Opening: Start with the most compelling line.

## Render parameters
- Grade filter: `eq=contrast=1.14:saturation=0.8:brightness=-0.035:gamma=1.0,colorbalance=rs=0.06:gs=0:bs=0.02:rm=0.02:gm=0:bm=0:rh=0:gh=0:bh=0`
- Framing: `fill` (letterbox background: dark)
- Pace: about 2.5 s per clip
- Accent: #FF967D; font: Lato Black, bold, upper case
- Text preset: `outline-big`
- Caption preset: `bold-pop`, position lower
- Transition: `radial`, 0.5 s
- Effect rotation: `ken-burns`, `glow-bloom`
- Overlay treatment: letterbox
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "podcast-intro"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 2.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: ken-burns, glow-bloom.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "radial", "duration": 0.5}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "outline-big"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "bold-pop"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
