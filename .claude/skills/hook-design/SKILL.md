---
name: hook-design
description: "Design a strong and accurate opening hook for the first 1.5 seconds."
---

# Hook (0-1.5 s)
Choose one, only if the footage supports it:
- **Result first** (curiosity gap): show the outcome, then how.
- **Bold claim**: only true, supported wording.
- **Question** the video answers.
- **Before/after** contrast.
- **Action mid-motion** (pattern interrupt).
- **"Watch till the end"**: only with a real payoff.

- [ ] First frame already shows the subject; no logo, greeting or black.
- [ ] At most 6 words on screen, in the audience's language, off the face.
- [ ] The video delivers what the hook promises.
- [ ] One flash-forward at most; never splice words into a sentence that was not said.

Apply with `add_clip` index 0 or `move_clip`, then an optional `add_text`. Check with `get_render_frames {"start":0,"end":1.5}`.
