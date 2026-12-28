---
name: speed-ramps
description: "Speed up or ramp non-speech footage."
---

- Apply only where `silences` / transcript show no speech.
- `set_speed {"id":CLIP,"speed":2}` or a ramp `{"id":CLIP,"from":1,"to":2.5}` (range 0.25-4). Split first to isolate the span.
- Ramps keep clip order but change later timings; do this before captions.
- Never speed up testimony, safety technique or anything where timing is evidence.
