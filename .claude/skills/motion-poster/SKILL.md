---
name: motion-poster
description: "Make a poster-style kinetic-type Reel from text alone (no footage) with generate_motion_scenes."
---

Call `mcp__zimi__generate_motion_scenes` once; V1 must be empty (or hold earlier motion scenes, which are replaced).

- `lines`: 1-14 short lines in the operator's own words (90 characters max; 2-5 words reads best). Or give `brief`.
- Scene choice is automatic: first line slams in; a number, year or "A → B" line flips; a line ending "!" bursts; `images` (PNG/JPG cut-outs from `list_media`) scale in over a circle.
- `cta` (60 max) is the last scene. `palette` red (default), mono, cream or `{bg,ink,accent}`. `beat` 1.2-4.0 s per scene. `music` only an operator-supplied audio file. `sound`: `sfx` (default, original synthesized effects), `sfx+bed` (adds a simple beat; skipped when `music` is given) or `none`.

The text is baked into the clips: do not add titles or captions on top. Never invent facts, numbers or offers. If the user asked for a video without giving the wording, propose short lines and confirm them first.

Then render:
- Interactive session: `generate_motion_scenes` creates a project if none is open (use `create_project` first for a fresh one when the current project holds footage). Then `render {"quality":"preview"}` (`full` if asked), `job_status {"wait":45}` until done or failed, `get_outputs`, and report the path and QA result exactly. Share `studio_url`.
- Headless run (no `render` tool): call `request_preview_render`; the worker renders after the session.
