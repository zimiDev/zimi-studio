---
name: style-challenge-recap
description: "Challenge Recap (Social) look for supplied footage. Use when the job style is challenge-recap."
---

# Challenge Recap
Family: Social. Direction: Show real challenge rules, attempts and outcome; no risky stunts.
Opening: Open with the stakes.

## Render parameters
- Grade filter: `eq=contrast=1.16:saturation=1.15:brightness=-0.01:gamma=1.0,colorbalance=rs=0:gs=0:bs=0:rm=0:gm=0:bm=0:rh=0.05:gh=0:bh=-0.05`
- Framing: `fill` (letterbox background: accent)
- Pace: about 3 s per clip
- Accent: #E4E77A; font: Liberation Sans Narrow, bold, upper case
- Text preset: `price-tag-free`
- Caption preset: `emoji-free-impact`, position lower
- Transition: `zimi-shutter`, 0.3 s
- Effect rotation: `shake-subtle`, `punch-in`, `freeze-hold-end`
- Overlay treatment: slashes
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "challenge-recap"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 3 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: shake-subtle, punch-in, freeze-hold-end.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "zimi-shutter", "duration": 0.3}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "price-tag-free"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "emoji-free-impact"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
