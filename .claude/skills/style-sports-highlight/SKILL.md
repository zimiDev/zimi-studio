---
name: style-sports-highlight
description: "Sports Highlight (Film) look for supplied footage. Use when the job style is sports-highlight."
---

# Sports Highlight
Family: Film. Direction: Favor authentic action and clear chronological context.
Opening: Open with an exciting action shot.

## Render parameters
- Grade filter: `eq=contrast=1.2:saturation=1.2:brightness=-0.015:gamma=1.0,unsharp=5:5:0.6`
- Framing: `fill` (letterbox background: dark)
- Pace: about 2 s per clip
- Accent: #E8F17C; font: Liberation Sans Narrow, bold, upper case
- Text preset: `headline-slam`
- Caption preset: `outline-heavy`, position lower
- Transition: `zimi-sweep`, 0.3 s
- Effect rotation: `punch-in`, `shake-subtle`, `freeze-hold-end`
- Overlay treatment: slashes
- Safe-area margins: top 11%, bottom 22%, sides 11%

## Apply with MCP tools
1. `mcp__zimi__set_project` `{"style": "sports-highlight"}` (the renderer takes grade, font, framing and overlay from the style).
2. Cut to about 2 s per beat with `add_clip` / `trim_clip`, never through a word or action.
3. Per V1 clip in order, cycle `mcp__zimi__set_effect` through: punch-in, shake-subtle, freeze-hold-end.
4. From the second clip, `mcp__zimi__set_transition` `{"id": CLIP, "type": "zimi-sweep", "duration": 0.3}` (at most half the clip length).
5. Hook title: `mcp__zimi__add_text` `{"text": HOOK, "start": 0, "duration": 2.5, "preset": "headline-slam"}`.
6. With transcript consent only: `mcp__zimi__set_captions` with `"style": "outline-heavy"`.

Use only authorized footage. Do not invent quotes, results or claims. Legibility, crop, motion and audio need review in an actual preview.
