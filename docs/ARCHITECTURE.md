# ZIMI Studio v0.4: architecture contract

This file is the shared contract between modules. Change a signature here first, then in code.
All code is Python ≥ 3.10 standard library + FFmpeg. Optional: `faster-whisper` (transcription).
No other runtime dependency, no build step for the web UI.

## Principles
1. **One source of truth:** `projects/<job>/timeline.json` (`studio/timeline.py`, schema `zimi.timeline/1`).
2. **All edits go through `timeline.apply_op(job, op, actor)`**, whoever makes them: browser (`origin:user`),
   Claude Code agents via the local MCP server (`origin:claude`), or the deterministic assembler (`origin:stage`).
   Each op is validated, versioned, snapshotted for undo and emitted as a `timeline.op` event.
3. **Honest telemetry.** `origin` is one of:
   - `claude`: Claude Code lifecycle hooks and MCP ops made by a real agent,
   - `stage`: deterministic pipeline stages,
   - `user`: the operator,
   - `system`: job bookkeeping.

   The UI must show `claude` and `stage` differently. Never synthesize `claude` events.
4. **Local-first and private.** No network access is needed by default. Network use (Claude mode, trend web research,
   whisper model download) needs explicit operator consent per job/action and is logged.
5. **Recoverable:** job state lives in `projects/<job>/state.json`. Rendered segments are cached by content hash, so a
   re-render or resume reuses finished work.

## Directories
```
input/                 operator media (video/audio/image), read-only to the pipeline
output/                final deliverables  <job>.mp4 .jpg .srt .ass .json .csv .xml .txt .qa.json
projects/<job>/        timeline.json, history/, events.jsonl, state.json, request.json, logs, segments/
projects/.cache/       analysis + transcript cache keyed by media hash (sha1 of name+size+mtime)
library/brands/<id>/   brand.json, logo.png, fonts/*.ttf|otf
library/templates/<id>.json
library/trends/<id>.json   trend evidence reports
```
`engine.ROOT` gives the project root. Add `LIBRARY = ROOT/'library'` and `CACHE = PROJECTS/'.cache'` in engine.py.

## Event record
`{"time": float, "origin": "claude|stage|user|system", "agent": str, "agent_id": str, "action": str, "message": str, ...}`
Append with `engine.append_event(job, record)` (stage helper: `engine.event(job, agent, action, **data)`).

| action | origin | extra fields |
|---|---|---|
| `timeline.created`, `timeline.op` | any | `op` (sanitized op dict), `target` (item id or null), `version` |
| `agent.started`, `agent.finished` | claude | `agent_type` |
| `tool.started`, `tool.finished`, `tool.failed` | claude | `tool`, `tool_use_id`, `args` (only for `mcp__zimi__*`, sanitized) |
| `session.started`, `session.finished` | claude | |
| `job.queued/started/stage/complete/failed/cancelled/interrupted/resumed` | system | `stage`, `status` |
| `analysis.*`, `transcribe.*` | stage | `file`, `progress` |
| `render.started`, `render.progress`, `segment.rendered`, `export.started`, `export.verified`, `complete` | stage | `index`, `progress` (0-100), `preview` (segment file name), `waveform` (list of floats), `output`, `artifacts`, `qa` |

## Modules and public functions

### studio/timeline.py (done; core contract)
`empty`, `from_plan`, `validate`, `load`, `create(job, tl, actor)`, `apply_op(job, op, actor) -> (tl, event)`,
`video_layout(tl)` → list of absolute `(start, end)` per V1 item (transitions overlap), `duration(tl)`, `item_duration(item)`,
`media_info(name, kinds)`, `OPS` (op names). Registries come from `studio.presets`.

### studio/presets.py (render workstream)
- `EFFECT_IDS`, `TRANSITION_IDS` (must include `'cut'`; others map to FFmpeg `xfade` transitions or custom ones),
  `TEXT_PRESET_IDS` (must include `'title'`), `CAPTION_PRESET_IDS` (must include `'clean'`).
- `STYLE_PRESETS: dict[style_id, dict]` for all 58 catalog styles. Each one has concrete render parameters: grade
  filter chain, fit, pace, accent, font family/weight/case, default text preset, default caption preset, default
  transition + duration, effect rotation, overlay treatment (grain, vignette, letterbox, border, paper texture…),
  caption position, and safe-area margins.
- `describe()`: a JSON-serializable summary for the UI and MCP.

### studio/render.py (render workstream)
- `render_timeline(job, quality='preview'|'full', encoder='auto', cancel_event=None) -> dict`
  returns `{'output': name, 'cover': name, 'artifacts': [names], 'qa': {...}}`. Steps:
  1. Normalize each V1 item into a cached segment (grade, reframe, keyframes, effect, speed/ramp, audio, volume).
  2. Composite: xfade transitions, overlay track, ASS text + captions (libass, brand fonts), audio mix with ducking,
     two-pass loudnorm.
  3. Encode, QA and package.

  It emits stage events and raises on failure.
- `render_frame(job, t, quality='preview') -> Path` (accurate JPEG still).
- `qa(path, tl) -> dict`: probe, duration, resolution, codec, loudness (ebur128), black/freeze detection and caption bounds.

### studio/encoders.py
`detect() -> {'cpu': True, 'nvenc': bool, 'vaapi': bool, 'qsv': bool}`, decided by a real 1-frame test encode and cached.
`video_args(encoder, quality) -> list`. Falls back to CPU (libx264).

### studio/subtitles.py
`build_ass(tl, width, height, preset_lookup, brand) -> str` for text track + captions. Animated presets: pop, karaoke word
highlight, fade-up, typewriter, box-highlight, lower-third, etc. All use original designs.

### studio/analysis.py (automation workstream)
- `analyze(name) -> dict` (cached): duration, fps, size, audio, `silences` [[a,b]], `scenes` [t], `loudness`
  {I, LRA, TP}, `energy` (per 0.5 s RMS), `motion` (per 0.5 s frame-difference), `focus_x` per scene (saliency centre
  for smart reframing, from edge plus motion energy on downscaled frames; this is not face tracking), `black` [[a,b]].
- `transcribe(name, language=None, model='small') -> dict` (cached): `{language, segments:[{start,end,text,words:[{start,end,word,prob}]}]}`.
  Raises `TranscriptionUnavailable` if faster-whisper is missing.
- `whisper_available() -> bool`.

### studio/autoedit.py (automation workstream)
`assemble(job, files, brief='', style='auto', fmt='9:16', target=30, language='auto', actor=None) -> dict`
Deterministic raw-footage → timeline. Every edit goes through `apply_op` with `origin:stage`. It returns a decision report
(why each moment was chosen) saved to `projects/<job>/decisions.json`. Includes silence removal, sentence-safe cuts,
hook-first ordering, style auto-pick (keyword + footage heuristics; labelled heuristic), smart reframe, captions from
word timings, B-roll placement when extra clips exist, speed ramps only on non-speech segments.

### studio/story.py
Story mode, used by `autoedit` when no file has speech (speech ratio < 0.1, or no transcript): acts by source position
(setup, conflict, climax, resolution), chronological shots, at most one flash-forward hook, end-credit roll excluded,
title lines taken only from the brief. Cuts sit on a beat grid (`PACES`: fast 120 BPM, balanced 100, calm 90; shot
lengths in beats, shorter in the climax, longer on the last shot). Shots are picked for a clear subject, motion and
sharpness; mostly-background moments are skipped. Fast/balanced: punch zooms, one or two speed ramps (only when
every source has no audio, or its transcript shows speech ratio < 0.02), a flash or whip at act changes, `kinetic-slam` titles. Calm is gentler.
Every choice is written to `decisions.json`. Sources over 120 s lose their first 5% (title cards).

### studio/quality.py
Read-only measurements. `report(names)`: blur (`blurdetect`), mean luma, and repeated footage from one difference hash
per second. `sync(a, b)`: offset between two recordings from log-energy onsets, 0.01 s resolution; raises `SyncError`
when the match is not reliable (short overlaps need a higher score).

### Optional V1 and V2 fields
V1: `smooth` (motion-compensated slow motion), `stabilize` (0-1, vidstab two-pass, `deshake` without it), `freeze`
(seconds one frame is held; `item_duration` returns it), `lead` / `tail` (J/L cuts; the mixer then re-reads source
sound). V2: `key` `{color, similarity, blend}`. Old timelines without these fields render as before.

### studio/reframe.py
`track(name)` (cached `*.subject.json`): per 0.5 s column profile of likely-subject pixels (colour, edges, motion; a
heuristic, not detection). `crop_path(track, a, b, fraction)` gives a smoothed, speed-limited crop path, stored as
`reframe.path` `[{t, x}]` on the V1 item and rendered as an animated crop. A shot is shown whole (`fit`) only when
the path cannot follow. `trim_clip` and `split_clip` drop the path.

### studio/sound.py
`parts(design, cuts, whoosh_cuts, total, bed)`: synthesized hits, whooshes, riser and a one-bar bed loop, using the
motion-mode shapes. `audio_master.design` (`set_project {sound}`) = `{bpm, bed, hits, level, duck_db, crossfade,
whoosh: [V1 ids], riser}`. With a design the renderer re-reads source audio with handles (short crossfade at every
cut), lowers it by `duck_db` under the bed or user music, and leaves the bed out when the timeline has music.

### studio/frames.py
Contact sheets of input footage for the `get_frames` / `get_scene_frames` MCP tools.

### studio/social.py
`package_copy(tl, transcript=None) -> {'post_caption','cta','cover_time','cover_text','hashtags'}` deterministic and
transcript-grounded. Hashtags come from a curated format/style/topic table plus at most two subject words; a credit
line is copied into the caption when the brief or media tags carry one. In local mode it is labelled `generated_by: template`. `pick_cover_time(job)` uses the sharpest/brightest frame.

### studio/jobs.py
`create(request) -> job`, `state(job)`, `set_stage(job, stage, status)`, `recover_on_startup()` (marks running jobs
`interrupted`), `resumable(job)`. Stages: `analyze → plan → edit → render → qa → package`.

### studio/worker.py
`python -m studio.worker <job>` runs the request in `request.json` by mode:
- `auto`: local deterministic assembly, then render.
- `claude`: Claude agents edit the timeline through MCP, then render.
- `render`: render an existing timeline.

Resume skips finished stages.

### studio/mcp_server.py (Claude workstream)
A minimal stdio JSON-RPC MCP server named `zimi` with no third-party deps. With env `ZIMI_JOB` it is bound to one job
(headless bridge). Without it (interactive `claude`, registered by `.mcp.json` through `scripts/zimi-mcp`) it starts with
no current project and adds the session tools `list_projects`, `create_project`, `open_project`, `render`, `job_status`,
`get_outputs`, `studio_url`; `request_preview_render` is replaced by `render`. No tool takes a filesystem path.
- Read tools: `get_project`, `get_timeline`, `list_media`, `get_analysis`, `get_frames`, `get_scene_frames`, `get_transcript`, `list_styles`, `list_presets`, `get_trend_report`.
  `get_frames {file, start?, end?, count<=16, width<=320}` and `get_scene_frames {file}` (at most 30 scenes) return an MCP
  image (JPEG contact sheet with source times) plus the times as text; they are cached under `projects/.cache`. Calling
  them sends those frames to Claude.
- Edit tools: one per timeline op (`add_clip`, `trim_clip`, …, `set_meta`). They call `apply_op` with `origin:claude` and
  the agent identity recorded by the PreToolUse hook, so the UI shows which real agent made which edit.
- `request_preview_render` (job-bound mode; records the wish).

### studio/runner.py
Starts and reports on the worker for the MCP session tools and the CLI: `running_job()`, `queue`, `spawn`, `start`,
`report(job)`, `outputs(job)`, `projects()`, `studio_url(job)`. It refuses to start while any job has a live worker.

### studio/cli.py
`./zimi` (or `python3 -m studio.cli`): `serve`, `styles`, `media`, `motion`, `assemble`, `render`, `status`, `projects`.
`motion`, `assemble` and `render` run the worker in the foreground.

### studio/claude_bridge.py
`run_agents(job, request) -> None`. It runs headless `claude -p` with the project agents, `--mcp-config` limited to the
`zimi` server, built-in tools limited to `Agent`, bounded turns/time/budget, and stream-json parsed for session/subagent
structure. It requires explicit consent and has no fake fallback.

### studio/telemetry.py
Hook entry point. Sanitizes and appends `claude` events (interactive sessions: see docs/AGENT_TELEMETRY.md). Tool args are recorded only for `mcp__zimi__*` tools (numbers,
ids, enums and ≤80-char text). It also writes `projects/<job>/actors.jsonl` so the MCP server can attribute ops.

### studio/trends.py, studio/brand.py (library workstream)
Trend evidence store and report builder (manual evidence, optional consented web research, optional Instagram Graph
API provider that needs the operator's own token). Brand kits (colors, fonts, logo, safe placement) and reusable templates.

### studio/server.py + web/ (UI workstream)
Loopback-only HTTP server with Host/Origin checks. It uses SSE `/api/stream/<job>` for live events, with polling fallback.
Endpoints are listed in docs/API.md (owned by the UI workstream).
