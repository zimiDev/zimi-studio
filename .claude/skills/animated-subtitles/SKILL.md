---
name: animated-subtitles
description: "Build word-timed animated captions from a permitted transcript."
---

# Animated subtitles
1. Finish cuts, speed and transitions first.
2. `get_project` (clip in/out/start/speed) and `get_transcript {"words":true}`.
3. timeline = clip.start + (source_time - clip.in) / clip.speed. Keep only words inside the clip. With a ramp use the mean of from/to and flag it as approximate.
4. Group 1-3 words for hype, a short phrase (up to about 6) for calm; at most 2 lines; no overlaps; break at sentence ends and pauses.
5. Start within 80 ms of the spoken word.
6. `set_captions {"items":[...],"style":PRESET}`; presets come from `list_presets` (karaoke, box-word, bold-pop, clean). Include `words` for keyword highlight.
7. Editing a caption's words later drops its word timings. Never paraphrase speech; flag unclear words.
