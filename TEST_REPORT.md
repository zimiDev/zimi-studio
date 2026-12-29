# Verification report: VIDROK 1.0.0 (2026-12-29)

Status: **release candidate**. Everything below passed except the Claude agent session, which was not run.

| Check | Where | Result |
|---|---|---|
| Unit, integration, rendering, security | Python 3.10 and 3.13 on Ubuntu (CI) and 3.13 locally | 165 run, 164 passed, 1 skipped (needs a local speech model) |
| Browser end to end, 1440×900, 1024×768, 390×844 | Chrome (CI and local) | PASS, zero console errors |
| Docker build, render inside, non-root, read-only, no egress | CI | PASS |
| Real footage to finished video | CI | PASS, details below |
| **Live Claude agents** | - | **NOT RUN for 1.0**: Claude Code was not signed in where this was tested |

## Real footage
`scripts/real_footage_test.py` with 150 s of an unedited NASA interview feed and 24 s of NASA B-roll (public domain),
faster-whisper `small`, 4 CPU cores, FFmpeg 8.0.1. Local pipeline, no Claude agents. Measured before the last change to hook selection;
CI repeats it on every push and keeps the video as the `real-footage-video` artifact.

| | |
|---|---|
| Output | 28.3 s, 1080×1920 H.264, 25.9 MB |
| Edit | 4 clips, 3 B-roll shots, 21 captions, 2 transitions, 1 moving crop, speech denoised |
| Loudness | -14.1 LUFS, true peak -1.4 dBTP |
| Captions against a new transcription of the finished video | 99.5% |
| Time | 180 s in total: 64 s analysis and transcription, 115 s render |
| Footage analysis alone | 26.3 s, was 41.6 s before 1.0 |

The caption figure compares two runs of the same speech model. It shows that captions match the delivered sound; it is not a measure of
how well the model understands speech.

## Not verified
- Claude agents on 1.0, and their editing quality on real footage. Last recorded live runs: v0.3 below and the 0.4 session in the README.
- The look of the real-footage video by a person: framing, title and transition taste.
- Uzbek and Russian speech accuracy, macOS, GPU encoders, Instagram Graph API with a real account. Windows is not supported.

---

# Earlier report: v0.3 (2026-12-28)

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
