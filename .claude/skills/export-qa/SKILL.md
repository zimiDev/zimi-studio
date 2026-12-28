---
name: export-qa
description: "Verify the timeline before render and report export quality honestly."
---

Before render (`get_project`): duration <= target, hook early, captions ordered and matching the transcript, meta grounded, only selected files. After render, resolution, codec, duration, loudness and black/freeze checks come from the worker's QA report, which agents cannot produce; `get_render_frames` shows that report and still frames of the result. Playback, crop and audio review are manual; report untested items.
