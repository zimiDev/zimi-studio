# Verification report: v0.3 (2026-12-28)

## Environment
Linux, 8 cores, 14 GB RAM, Python 3.14.4, and FFmpeg 8.0.1 (libx264, libass, xfade, loudnorm).

| Component | Status |
|---|---|
| faster-whisper 1.2.1 + `small` model | in `./.venv` |
| Claude Code 2.1.358 | authenticated (claude.ai) |
| Google Chrome | available |
| Docker | daemon not accessible to this user (socket permission) |
| GPU | no NVIDIA, and VAAPI init fails |

## Automated tests: PASS
`.venv/bin/python -m unittest discover -s tests`: **101 tests, OK** (≈130–195 s).

| Suite | Tests | Covers |
|---|---|---|
| test_timeline | 7 | ops, validation, undo/redo, attribution, migration |
| test_render | 15 | all effects, transitions, text/caption presets and 58 styles render; 58 styles pairwise distinct; xfade timing; speed/ramp; keyframe motion; loudness ±1.5 LU; segment cache; frame render; cancel |
| test_automation | 12 | silence/scene timing ±0.15 s; saliency focus; sentence-safe autoedit; caption remap; jobs/recovery/resume; worker E2E; local transcription of synthetic speech |
| test_agents | 15 | MCP protocol; tool schemas; MCP edit → event attribution; telemetry sanitization; bridge with a fake CLI; agent/skill frontmatter |
| test_library + test_security | 25 | trend evidence rules; brand kits/fonts/logos; templates; compose/Dockerfile/start.sh checks; secret scan |
| test_http + test_ui_static + test_pro + test_studio | — | API, security headers, Host/Origin, uploads, SSE resume, real render job, cancel, static UI integrity |

`tests/browser_e2e.py`: **PASS, zero console errors**, in real Chrome via CDP at desktop 1440×900, tablet and mobile 390×844. Covered: upload, project, ops through UI interactions, touch trim, local assemble and preview render. Screenshots were inspected manually. The agent-cursor screenshots in that test use labelled fixture events.

## Live Claude multi-agent run: PASS (synthetic footage)
Job `a2443d3ad4dd`, started through `POST /api/assemble` in mode `claude`, with consent.

Footage was synthetic: a flite TTS talking-head clip and testsrc B-roll, each labelled "SYNTHETIC" in frame. The files were deleted afterwards.

**Session:**
- `success`, 14 turns, 0 permission denials, $0.75 (API-equivalent cost reported by the CLI);
- 10 subagent delegations, and 12 distinct real agents emitted hook events;
- 16 timeline edits through MCP, **all attributed via the exact tool-use id (`meta`)**.

**Editorial behaviour observed:**
- the filler "um" was removed;
- an unverifiable numeric claim was dropped, with the reason recorded in project notes;
- the post caption and CTA used the spoken text.

**Render QA:** 540×960 H.264, duration 17.667 s (expected 17.66), −13.9 LUFS, TP −4.4 dBTP, captions 16 pages and ≤2 lines, no black or frozen spans.

**Defects found by inspecting frames, all fixed and re-verified by re-render:**
1. Subtitle word gaps were swallowed by heavy outlines. Words are now padded in proportion to outline width, for captions and titles.
2. `auto` reframe trusted agent-supplied coordinates (0.5). It now uses the measured saliency focus of the clip range.

## Not verified (blockers)
- **Real-world footage.** All media so far was synthetic. Waiting for operator-supplied authorized clips. Grades, style legibility, reframing on people, and the quality of sentence/hook selection still need judging on real video.
- **Uzbek and Russian transcription accuracy, and human speech.**
- **Docker build and runtime, and the no-egress check.** Needs Docker access: `sudo usermod -aG docker $USER`, then log in again. Steps are in docs/DEPLOY.md.
- **GPU encoders (NVENC/VAAPI/QSV).** Tested at the argument level only; `auto` selects CPU here.
- **Instagram Graph API provider.** Tested against a mock only; the API version and fields need checking against Meta's current docs.
- **Not exercised in the browser:** file-picker and drag-drop upload, brand logo/font upload, template apply, the keyframe editor UI, and real touch devices.

## Known limitations
- The live proxy preview is approximate: effects and grade appear only in renders, and transitions preview as crossfades. "Accurate frame" and "Rendered" show real FFmpeg output.
- Hook titles written by agents may paraphrase. They are on-screen text, not quotes.
- A caption page can end on a short function word.
- Long sentences are never split, so an assembly can come out shorter than the target.
- MCP attribution falls back to FIFO when no tool-use id is present; that path can swap two near-simultaneous calls of the same tool.
- Timeline locking is per process: an operator editing during a Claude session may race with agent edits. The server returns 409 while a worker is editing.
