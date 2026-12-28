---
name: smart-reframe
description: "Choose the crop centre when fitting footage to 9:16, 1:1 or 4:5."
---

1. `get_analysis` returns `focus`, a list of {start, end, x, y} per scene (source time): a saliency estimate from edges and motion, not face tracking.
2. Full-bleed: `set_reframe {"id":CLIP,"mode":"manual","x":X,"y":Y,"fit":"fill"}` using the `focus` entry that covers the clip.
3. Screen recordings and UI: prefer `"fit":"fit"` so nothing is cut off.
4. Use `mode:"center"` when there is no reliable focus. One centre per clip; split at scene changes if the subject moves.
5. You cannot see the frame: always report that crops need visual review.
