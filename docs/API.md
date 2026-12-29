# VIDROK HTTP API

Served by `python3 -m studio.cli serve [--port 8765] [--host 127.0.0.1]` (or `./zimi serve`). The MCP `studio_url` tool links to `http://127.0.0.1:8765/?view=studio#<job>` (port from `ZIMI_PORT`).

## Security model
- Loopback bind by default. A non-loopback `--host` is refused unless `ZIMI_CONTAINER=1` or `ZIMI_ALLOW_LAN=1`
  (LAN mode accepts only IP-literal `Host` headers). There is no user authentication: do not expose it to untrusted networks.
- Every request checks `Host`, `Origin` and `Sec-Fetch-Site`; failures return 403.
- Responses carry `nosniff`, `no-store`, `no-referrer`, `X-Frame-Options: DENY`; HTML carries a `self`-only CSP.
- JSON POSTs require `Content-Type: application/json` and are limited to 2 MB.
- Errors are `{"error": "..."}` (at most 250 characters, absolute paths stripped).
- `503 {"error": "<feature> not available yet"}` means an optional module is missing.

Status codes: 400 invalid, 403 not local, 404 unknown, 409 busy/duplicate, 411, 413 too large, 415, 422 media could not be processed, 503.

## GET
| path | result |
|---|---|
| `/api/health` | `{ok, app, busy}` |
| `/api/capabilities` | `{claude, whisper, whisper_checked, render, encoders, presets, formats, ops, motion: {palettes, beat: {min,max,default}, max_lines, max_line_chars, max_cta_chars, max_images, style, sounds}, modules}` |
| `/api/styles` | style catalog |
| `/api/media` | input files: `{name, kind, size, duration, width, height, audio, codec, analyzed}` |
| `/api/media/<name>/analysis` | cached or computed video analysis; `202 {status: running}` while still working (poll) |
| `/api/media/<name>/waveform` | `{rate: 4, peaks: [0..1], audio}` from the source audio, cached |
| `/api/media/<name>/thumbs?n=8` | one horizontal JPEG sprite of `n` (1–24) frames, cached |
| `/api/source/<name>` | source file (byte ranges) |
| `/api/jobs` | `{active, queue: [job], jobs: [{job, state, version, title, format, mode, running, queued, outputs, updated}]}`; `queued` is the position in the queue, 0 when not waiting |
| `/api/jobs/<id>` | the same plus `resumable, segments, decisions, busy` |
| `/api/timeline/<id>` | `zimi.timeline/1` |
| `/api/events/<id>?offset=N` | `{events, offset}` (polling fallback; offset counts log lines) |
| `/api/stream/<id>?offset=N` | Server-Sent Events. `id:` is the log line number; `Last-Event-ID` resumes. Heartbeat comment every 15 s. After a terminal event, 2 s of quiet and no running worker, the server sends `event: end` and closes. |
| `/api/segment/<id>/<file>` | rendered segment (ranges) |
| `/api/frame/<id>?t=SEC&q=preview\|full` | accurate JPEG rendered by FFmpeg |
| `/output/<file>[?download=1]` | `<job>[.preview].(mp4\|jpg\|json\|csv\|xml\|srt\|ass\|txt\|qa.json)` |
| `/api/brands`, `/api/brands/<id>` | brand kits |
| `/api/templates` | templates |
| `/api/trends`, `/api/trends/<id>`, `/api/trends/<id>/markdown` | trend evidence reports |

## POST
| path | body | result |
|---|---|---|
| `/api/upload?name=` | raw file. Video ≤ 1 GB, audio/image ≤ 50 MB; never overwrites | 201 media record |
| `/api/projects` | `{files, format, style, language}` | 201 `{job, timeline, skipped}`. Video goes to V1, audio to A2, images to V2. `style: auto` starts as `talking-head`. |
| `/api/op/<id>` | `{op, ...}` (see `capabilities.ops`) | `{timeline, event}`. Actor is always `user`; keys starting `_` are dropped. 409 while an auto/claude worker is editing this job. |
| `/api/render/<id>` | `{quality: preview\|full, encoder: auto\|cpu\|nvenc\|vaapi\|qsv}` | 202 `{job}` |
| `/api/assemble` | `{mode: auto\|claude, files, brief, style\|auto, format, duration (3–600), language, transcribe, consent, trend_ids, pace: calm\|balanced\|fast, quality}` | 202 `{job, queued}`. `claude` requires `consent: true` and a signed-in Claude CLI. `files` needs at least one video; music and images are laid under and over it. |
| `/api/motion` | `{lines (1–14, ≤90 chars each) or brief, cta (≤60), language: uz\|en\|ru, format, palette: red\|mono\|cream\|{bg,ink,accent} as #RRGGBB, beat (1.2–4.0 s), images (≤8 image names in input/), music (audio name in input/ or null), sound: sfx (default)\|sfx+bed\|none, quality: preview\|full}` | 202 `{job}`. Poster-style kinetic type from text, no footage. Scene clips are written to `input/motion-<job>-*.mp4` at full format size. `sound` is synthesized locally with FFmpeg (hits, whooshes, ticks, sweeps; `sfx+bed` adds a simple pulse and kick). With `music`, the file plays on A2, ducked under the effects, and the bed is left out. Unknown fields are rejected. |
| `/api/cancel` | `{job}` | removes a waiting job from the queue, or sends SIGTERM to the worker process group (SIGKILL after 8 s) |
| `/api/resume/<id>` | `{}` | 202 `{job}` |
| `/api/brands` | `{name, colors{primary,secondary,text,background}, logo_position, ...}` | 201 brand |
| `/api/brands/<id>` | partial brand | brand |
| `/api/brands/<id>/logo` | raw PNG/JPEG ≤ 5 MB | |
| `/api/brands/<id>/font?name=` | raw TTF/OTF ≤ 10 MB | `{file, family}` |
| `/api/templates` | `{job, name}` | 201 template |
| `/api/templates/<id>/apply` | `{job, values}` | `{timeline, applied, skipped}` |
| `/api/trends` | `{niche, country, language, audience}` | 201 report |
| `/api/trends/<id>/evidence` | `{url, observed_on, pattern, source_type, confidence, ...}` | 201 evidence |

One heavy job (assemble or render) runs at a time; up to 20 more wait in a queue. After a server restart, waiting jobs are `interrupted` and can be resumed. Workers are started as
`python -m studio.worker <job> [--resume]` using `.venv/bin/python` when present.
`jobs.recover_on_startup()` runs when the server starts.
