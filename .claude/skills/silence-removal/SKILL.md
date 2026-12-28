---
name: silence-removal
description: "Remove dead air using measured silences without cutting words. Use when tightening speech footage."
---

1. `get_analysis {"file":F}` gives `silences` as source `[a,b]` pairs.
2. Cut only silences longer than about 0.6 s; keep about 0.15 s on each side. Keep pauses that carry meaning or comedic timing.
3. With a transcript, check that no word overlaps the removed span.
4. New cut: `add_clip` once per kept span. Existing clip: `split_clip` at both boundaries (`at` = (source_time - in) / speed), then `delete_item` the silent piece.
5. `get_project` to confirm order and duration. Report seconds removed. Splitting clears the clip's keyframes and ramp.
