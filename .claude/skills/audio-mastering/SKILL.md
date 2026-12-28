---
name: audio-mastering
description: "Set loudness target, denoise, ducking and track volumes for intelligible speech."
---

- Read `get_analysis` `loudness` {I, LRA, TP}. State the measured values you used.
- `set_project {"target_lufs":-14,"duck":true}` for social delivery. Enable `denoise` only if the source is noisy or the operator asks; it can dull speech.
- `set_audio` mutes noise-only clips or balances levels (0 to 2; avoid boosting clipped audio).
- Music: only an operator-supplied file, `add_audio` with role `music`, volume about 0.15-0.25, fades. Never fetch or suggest copyrighted tracks.
- The renderer performs loudness normalisation; verify by listening and by the worker's measured QA.
