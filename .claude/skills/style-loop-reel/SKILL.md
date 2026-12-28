---
name: style-loop-reel
description: "Loop Reel (Social) look for supplied footage. Use when the job style is loop-reel."
---

# Loop Reel
Family: Social. Direction: Plan matching first/last visuals and sound; verify seamlessness manually.
Opening: Open on the end-linked motif.

## Render parameters
- Grade filter: `eq=contrast=1.05:saturation=1.1:brightness=0.0:gamma=1.0,colorbalance=rs=0:gs=0:bs=0:rm=0:gm=0.01:bm=0.04:rh=0:gh=0:bh=0`
- Framing: `fill` (letterbox background: blur)
- Pace: about 3 s per clip
- Accent: #8ADCEE; font: Ubuntu, bold, sentence case
- Text preset: `title`
- Caption preset: `karaoke`, position lower
- Transition: `fade`, 0.4 s
- Effect rotation: `pulse-zoom`, `none`
- Overlay treatment: border-thin
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "loop-reel"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: pulse-zoom, none.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "fade", "duration": 0.4}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "title"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "karaoke"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
