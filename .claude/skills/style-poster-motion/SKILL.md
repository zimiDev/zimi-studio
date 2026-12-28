---
name: style-poster-motion
description: "Poster Motion (Motion) look for supplied footage. Use when the job style is poster-motion."
---

# Poster Motion
Family: Motion. Direction: One image and one strong line per beat, oversized type within safe area.
Opening: Lead with the poster headline.

## Render parameters
- Grade filter: `eq=contrast=1.2:saturation=1.15:brightness=-0.01:gamma=1.0`
- Framing: `fit` (letterbox background: accent)
- Pace: about 2.5 s per clip
- Accent: #FF9B83; font: Liberation Sans Narrow, bold, upper case
- Text preset: `headline-slam`
- Caption preset: `emoji-free-impact`, position bottom
- Transition: `coverleft`, 0.3 s
- Effect rotation: `punch-in`, `push-out`
- Overlay treatment: border
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "poster-motion"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 2.5 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, push-out.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "coverleft", "duration": 0.3}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "headline-slam"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "emoji-free-impact"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
