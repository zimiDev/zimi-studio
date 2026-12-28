# ZIMI Studio v0.3: implementation checklist

Status legend:

| Mark | Meaning |
|---|---|
| ✅ | verified by a test or manual run (evidence noted) |
| 🟡 | implemented, but only partly verified |
| ⏳ | in progress |
| ⛔ | blocked (reason noted) |
| ☐ | not started |

Nothing is "production-ready" unless every item in its section is ✅.

## Phase 0: Audit (2026-12-28)
- ✅ Read all v0.2 code, docs, 13 agents and 79 skills. Baseline 9/9 tests pass. Backup at `../zimi-studio-pro-v0.2-baseline.tar.gz`.
- ✅ Defects found in v0.2:
  1. The 58 styles differ only in pace, 5 grades, fit and accent.
  2. Fades are per-segment, not crossfades.
  3. Audio has a limiter only; there is no loudness target.
  4. No silence removal, reframing, semantic selection or word-level subtitles.
  5. Claude agents could only *plan*, and UI cursors were placed by role, not by operation.
  6. The UI polled every 380 ms, with no undo, keyframes or trim handles.
  7. compose `internal: true` probably breaks the published port.
  8. No job recovery.
  9. Errors in actor validation (found in the new code, fixed).
- ✅ Environment:
  - Claude CLI 2.1.358 is authenticated.
  - Docker socket: permission denied for this user ⛔.
  - VAAPI init fails and there is no NVIDIA GPU, so GPU encoding can't be tested on hardware ⛔.
  - Google Chrome is present.
  - No faster-whisper, numpy or OpenCV.
  - No real footage on disk ⛔ (needs footage supplied by the operator).

## Phase 1: Core contract
- ✅ `studio/timeline.py`: multi-track schema, 20 validated ops, atomic versions, undo/redo, actor-attributed `timeline.op` events (tests/test_timeline.py 7/7).
- ✅ `docs/ARCHITECTURE.md`: module contract.

## Phase 2: Video engine
- ✅ presets.py: 32 effects, 30+ transitions (xfade + 3 original), 16 text presets, 9 caption presets, 58 concrete style presets that are pairwise distinct (test_render)
- ✅ render.py: cached segments, xfade composite, B-roll/PiP, ASS text/captions, keyframes, speed/ramps, ducking, two-pass loudnorm (−13.9 LUFS measured), QA, frame render, cancel
- 🟡 encoders.py: CPU verified. NVENC/VAAPI/QSV tested at the argument level only ⛔ (no hardware)
- ✅ subtitles.py: animated presets; word spacing under heavy outlines fixed after frame inspection

## Phase 3: Raw-footage automation
- ✅ analysis.py: measured silences, scenes, loudness, energy, motion, saliency focus, sharpness; local faster-whisper (FFmpeg decode)
- 🟡 autoedit.py: sentence-safe, silence/filler removal, hook-first, auto style, reframe, captions, B-roll, ramps, decisions.json. Verified on synthetic speech only
- ✅ social.py: transcript-grounded caption, CTA, cover
- ✅ jobs.py + worker.py: state machine, recovery, resume and cancel (tested)

## Phase 4: Multi-agent integration
- ✅ mcp_server.py: `zimi` stdio MCP with 30 tools
- ✅ telemetry.py: sanitized hooks; live attribution via exact tool-use id
- ✅ claude_bridge.py: live authenticated run succeeded (14 turns, 0 denials, 10 delegations, 16 attributed edits)
- ✅ 15 agents (adds copywriter and brand), 88 skills (9 new); 58 style skills generated from real presets
- ✅ Live authenticated Claude run, verified end to end (synthetic footage)

## Phase 5: Trends, brands, templates, isolation
- 🟡 trends.py: evidence store, computed confidence, providers. Graph API tested against a mock only
- ✅ brand.py: brand kits (fonts, logo), templates (unit-tested; template apply not exercised in the browser)
- ✅ compose/Dockerfile hardening (static checks), start.sh one-command (run natively)
- ⛔ Docker runtime verification (socket permission)

## Phase 6: Editor UI
- ✅ server.py: API + SSE (tested)
- ✅ web/: multi-track timeline, live proxy preview, real-event agent cursors, responsive layout
- ✅ Real-browser E2E on desktop, tablet and mobile: zero console errors, screenshots inspected

## Phase 7: QA
- ✅ Full suite: 101/101
- ✅ Live Claude multi-agent E2E
- ⛔ All 58 styles on real authorized footage (waiting for operator footage)
- 🟡 Output quality: loudness, timing and caption bounds measured; readability inspected on synthetic frames only
- ⛔ Docker clean install
