---
name: assemble-reels
description: "End-to-end professional workflow for turning supplied raw footage into an Instagram Reel. Use for 'assemble this for Instagram', montaj, Reels."
---

# Assemble this for Instagram
Defaults: 9:16, 30 s, language of the speech, burned-in captions when a transcript is permitted. Craft: skill `editing-craft`.

1. **Scope and intent.** `get_project`, `list_media`; `create_timeline` if none. State audience, the one takeaway, language, seconds. Ask before transcript text goes to Claude; only after a clear yes pass `"transcript_consent": true` to `create_project` or `open_project`. Without it, no captions.
2. **Look.** `get_scene_frames` per file, `get_frames` on every range you consider; `get_analysis`; `get_transcript` (consent only); trend report if an id was given.
3. **Beat sheet** (skill `storyboard`). No edit before it. Pick the style (`list_styles`, `set_project`) and call it a judgement.
4. **Assemble.** `add_clip` hook first; remove measured silences; cut on action; total within target. Speed and transitions now.
5. **Frame and look.** `set_reframe` per clip from what you saw; B-roll if supplied; one grade.
6. **Words and sound.** Punch-ins and hook title, `set_captions`, audio and mastering, `set_meta` (hook, caption, CTA, cover).
7. **Preview render.** `render {"quality":"preview"}`, `job_status` until done.
8. **Review** (skill `review-loop`): `get_render_frames` against the rubric.
9. **Fix and repeat** 7-8, at most 2 loops.
10. **Final.** `render {"quality":"full"}` only after PASS or the user's acceptance of the stated weaknesses. Report path, scores, QA result, what was not checked (sound, motion, sync).

Headless run (no `render` tool): steps 1-6, review from timeline and source frames, `request_preview_render`, and report the picture as NOT VERIFIED.

Nothing is published. Never claim an MP4 exists or passed QA before `job_status` or the worker's QA says so.

## Interactive sessions (the `zimi` server has `create_project` and `render`)
1. No current project: `create_project {"format":"9:16",...}`, or `list_projects` then `open_project {"job":ID}`.
2. Give the user the `studio_url` link early; if it is not reachable, say `./start.sh` starts it.
3. Edit only through the tools. `render` returns at once; one render at a time.
4. `job_status {"wait":45}` until `done`, `failed` or `interrupted`; `get_outputs` for paths. No `done` means no video.
