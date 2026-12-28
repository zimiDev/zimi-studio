# Edit plan format
Use existing input filenames only, no absolute paths, no traversal. Each clip has an actual start and duration (seconds). Title is an optional short line for the first 3 seconds. Style must exist in catalog. Supported formats: 9:16, 16:9, 1:1. Total duration up to 180s, max 100 clips. The example is illustrative, not real footage.
```json
{
  "style": "saas-demo",
  "format": "9:16",
  "language": "en",
  "clips": [
    {"file": "demo.mp4", "start": 2.5, "duration": 3, "title": "Meet our product"},
    {"file": "demo.mp4", "start": 9, "duration": 5, "title": ""}
  ],
  "notes": "Verified excerpt order."
}
```
Each file and duration is validated by ffprobe before an export. Validate meaning/accuracy separately. Each clip can include captions: a list of {"start":0.1,"end":1.2,"text":"Verified words"} objects. Times are relative to the clip, non-overlapping, limited to 100 characters each; the renderer burns them in. Advanced motion requires separate implementation and testing.

## v0.2 effects and transitions
Each clip may have `effect` (none, fade, zoom-in, zoom-out, slide-up, vignette, mono, warm-glow, letterbox, film-grain, soft-focus, crisp, cool-glow, desaturate, pan-left, pan-right, framed, high-contrast), and `transition` (cut, fade-black, fade-white). Fades are per-segment fades, not overlapping dissolves. The renderer applies the selected recipe grade, framing and accent, plus its per-clip effects. `post_caption`, `trend_status`, and `trend_notes` are editorial metadata. More complex effects are not yet implemented.
