# Changelog

## 1.0.0 (unreleased)
ZIMI Studio is now **VIDROK**, with a new logo and colours. `./zimi`, the `zimi` MCP server, `ZIMI_*` settings and old projects keep working.

### Fixed
- **Lost edits.** Two processes editing one project (agents, browser, worker) overwrote each other: 41 of 100 parallel edits vanished in a test. Edits now take a lock across processes.
- **Length and sync drift.** Each transition was rounded to whole frames by itself, so an edit with many cuts came out up to 0.4 s too long, with captions and sound shifted, or failed its own check.
- Music or images selected together with a video made the automatic edit fail. They are now used.
- Stabilization gave a different, sometimes poor, result on every run (about 4 in 10 were poor with FFmpeg 8). A fallback to the simpler method is now reported.
- "Claude ready" was shown when Claude Code was installed but not signed in.
- The browser test needed a newer FFmpeg than Ubuntu ships.

### Added
- **Render queue** with positions and cancel, instead of refusing a second job.
- One clear path for new users: drop files anywhere, **Make my video**, pick where it will be posted.
- Hesitation sounds ("um", "uh", "эм") are cut inside sentences too; the crop follows the speaker; noisy speech is denoised.
- A question that opens the video is followed by its answer, and flat replies ("Yeah, ...") no longer open it.
- CI jobs for the browser, Docker and real footage.

### Changed
- Footage is decoded once instead of twice: about 37% less analysis time on real footage.
- New videos render in full quality by default in the browser.

### Also new since 0.4.0
- **Freeze frame** (`freeze_frame`), **smooth slow motion** (`set_speed` with `smooth`), **stabilization** (`set_stabilize`).
- **J and L cuts** (`set_audio_offset`): sound leads or trails its picture.
- **Chroma key** for V2 overlays (`set_chroma_key`), with a matte taken before the grade and spill removal.
- **Voice enhancement** on the speech bus (`set_project` `voice`).
- **Footage report** (`get_footage_report`): blurry, dark and overexposed spans, and footage repeated between files.
- **Multicamera sync** (`sync_clips`): offset between two recordings from their sound; weak matches are refused.
- Inspector controls for the editing tools. Their result is visible in renders, not in the live proxy preview (freeze frames are).

## 0.4.0 (2026-12-28)
- **Motion mode:** text-to-motion reels with sound synthesized locally.
- **Studio view:** watch agent operations live in the browser.
- **Claude Code:** native `.mcp.json` registration and a standalone `zimi` MCP server with project, render and status tools.
- **Story mode** for footage without speech: tracked subject crop, beat grid, kinetic titles and a true-peak limiter.
- **Editor-grade agents** that look at footage and renders (`get_frames`, `get_scene_frames`, `get_render_frames`).
- **MCP:** `set_reframe` accepts `track`; `set_project` accepts `sound`.
- `./zimi` command line, English and Uzbek README, contribution files and CI workflow.

## 0.3.0
- Multi-track timeline with validated, versioned, undoable operations.
- Cached-segment render engine: 58 styles, effects, transitions, animated captions, loudness normalisation, QA report.
- Local raw-footage assembly with optional transcription.
- Claude Code agents editing through a local MCP server, with attributed telemetry.
- Brand kits, templates, evidence-based trend notes, hardened Docker files.

## 0.2.0
- Edit-plan based studio: style recipes, per-clip effects and fade transitions, burned-in captions.
