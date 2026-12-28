---
name: style-ai-workflow
description: "AI Workflow Reveal (Technology) look for supplied footage. Use when the job style is ai-workflow."
---

# AI Workflow Reveal
Family: Technology. Direction: Show input, visible processing, verified output; no fabricated agent events.
Opening: Show the before/after.

## Render parameters
- Grade filter: `eq=contrast=1.07:saturation=0.95:brightness=0.0:gamma=1.0,colorbalance=rs=0.04:gs=0:bs=0.08:rm=0.02:gm=0:bm=0.03:rh=0:gh=0:bh=0`
- Framing: `fit` (letterbox background: blur)
- Pace: about 3 s per clip
- Accent: #AA91FF; font: Ubuntu, bold, sentence case
- Text preset: `word-stagger`
- Caption preset: `box-word`, position lower
- Transition: `zimi-iris`, 0.5 s
- Effect rotation: `glow-bloom`, `parallax-drift`, `rgb-split`
- Overlay treatment: grid
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "ai-workflow"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: glow-bloom, parallax-drift, rgb-split.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "zimi-iris", "duration": 0.5}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "word-stagger"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "box-word"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
