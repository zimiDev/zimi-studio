---
name: style-founder-story
description: "Founder Story (Business) look for supplied footage. Use when the job style is founder-story."
---

# Founder Story
Family: Business. Direction: Keep first-person context, motivations and real milestones.
Opening: Open with the turning point.

## Render parameters
- Grade filter: `eq=contrast=1.06:saturation=0.9:brightness=0.0:gamma=1.02,colortemperature=temperature=4700`
- Framing: `fill` (letterbox background: dark)
- Pace: about 4 s per clip
- Accent: #F2BB83; font: Liberation Serif, bold, sentence case
- Text preset: `quote-card`
- Caption preset: `two-tone`, position lower
- Transition: `fadeblack`, 0.6 s
- Effect rotation: `ken-burns`, `zoom-in`
- Overlay treatment: grain
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "founder-story"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: ken-burns, zoom-in.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "fadeblack", "duration": 0.6}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "quote-card"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "two-tone"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
