---
name: style-storytime
description: "Storytime (Creator) look for supplied footage. Use when the job style is storytime."
---

# Storytime
Family: Creator. Direction: Build setup, turn and payoff using the actual story.
Opening: Introduce the unanswered question.

## Render parameters
- Grade filter: `eq=contrast=1.0:saturation=0.95:brightness=0.0:gamma=1.04,colortemperature=temperature=4800,curves=preset=vintage`
- Framing: `fill` (letterbox background: blur)
- Pace: about 4 s per clip
- Accent: #F9C77C; font: DejaVu Serif, bold, sentence case
- Text preset: `typewriter`
- Caption preset: `karaoke`, position center
- Transition: `fadeblack`, 0.5 s
- Effect rotation: `ken-burns`, `zoom-in`
- Overlay treatment: grain
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "storytime"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: ken-burns, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "fadeblack", "duration": 0.5}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "typewriter"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "karaoke"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
