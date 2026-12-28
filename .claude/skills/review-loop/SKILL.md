---
name: review-loop
description: "Critique your own render from contact-sheet frames and the QA report, fix, and repeat at most twice. Use after every preview render."
---

# Review loop
1. `render {"quality":"preview"}`, `job_status {"wait":45}` until `done`.
2. `get_render_frames {"start":0,"end":1.5,"count":4}`: would a stranger stop here?
3. `get_render_frames {"count":16}`: cover the sheet's order as a story, sound off. Zoom into weak spots with `start`/`end`.
4. Read `qa` (failed, warnings, LUFS, true peak) and `timeline_changed_since_render` (true: render again first).

## Rubric (0-5 each)
| Item | 3 means |
|---|---|
| Hook (first 1.5 s) | something clearly happening or promised |
| Story clarity without sound | a stranger gets the point |
| Pace and retention | no dead span, payoff present |
| Framing | subject visible, no awkward crop |
| Text and safe areas | readable, outside top 14 % / bottom 22 % |
| Audio | level on target, no cut inside a word |
| Technical | QA report has no failed check |

PASS: every item at least 3 and average at least 4.

## Fixing
- Each fix: `time, problem, exact edit, owner`. Order by impact: hook, story, framing, text, pace, audio.
- Timing changes first (they move captions and titles), then framing, then text.
- At most 2 revision loops. Then report honestly what is still weak; do not inflate scores.

## What you cannot see
Stills do not show motion, sync or sound. Say so. No render (headless) means NOT VERIFIED, not a pass.
