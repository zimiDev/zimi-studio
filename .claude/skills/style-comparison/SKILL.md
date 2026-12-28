---
name: style-comparison
description: "Side-by-side Analysis (Education) look for supplied footage. Use when the job style is comparison."
---

# Side-by-side Analysis
Family: Education. Direction: Use consistent comparison criteria; supplied clips can be sequenced in baseline.
Opening: Open with the comparison question.

## Render parameters
- Grade filter: `eq=contrast=1.06:saturation=0.95:brightness=0.0:gamma=1.0,colorbalance=rs=0.03:gs=0:bs=0.05:rm=0:gm=0:bm=0:rh=0:gh=0:bh=0`
- Framing: `fit` (letterbox background: dark)
- Pace: about 4 s per clip
- Accent: #B7A4FF; font: Liberation Sans, bold, sentence case
- Text preset: `kicker-label`
- Caption preset: `two-tone`, position bottom
- Transition: `revealleft`, 0.5 s
- Effect rotation: `none`, `pan-right`
- Overlay treatment: splitline
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "comparison"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 4 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: none, pan-right.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "revealleft", "duration": 0.5}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "kicker-label"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "two-tone"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
