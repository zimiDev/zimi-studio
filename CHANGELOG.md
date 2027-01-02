# Changelog

## Unreleased
- Rebranded to **VIDROK**: approved logo, favicon, startup/loading experience, editor identity, documentation, and new `./vidrok` CLI alias. Existing integrations retain their identifiers.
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
