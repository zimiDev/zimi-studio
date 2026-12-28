---
name: timeline-ops
description: "Reference for every mcp__zimi__ tool with argument examples. Use when editing the timeline."
---

# zimi MCP tools
Times are seconds. `in`/`out` are source times; `start`/`end` are timeline times. Item ids come from `get_project`. File arguments are bare names from `list_media`. Unknown fields are rejected. A rejected call changes nothing.

## Session (interactive sessions only)
| Tool | Example |
|---|---|
| list_projects | `{}` |
| create_project | `{"format":"9:16","style":"talking-head","language":"uz","files":["talk.mp4"]}` (empty timeline; add clips next) |
| open_project | `{"job":"0123456789ab"}` |
| render | `{"quality":"preview"}` — starts the worker and returns; one render at a time |
| job_status | `{"wait":45}` — status, stage, progress, QA |
| get_outputs | `{}` |
| studio_url | `{}` |

Order: create/open, edit, render, job_status until done or failed, report output and QA. Pass `transcript_consent: true` only after the user said yes.

## Read
| Tool | Example |
|---|---|
| get_project | `{}` |
| get_timeline | `{}` |
| list_media | `{}` |
| get_analysis | `{"file":"talk.mp4"}` |
| get_footage_report | `{}` or `{"files":["talk.mp4"]}` — blur, exposure, repeated footage |
| sync_clips | `{"a":"cam1.mp4","b":"cam2.mp4"}` — source time in b = source time in a + offset |
| get_transcript | `{"file":"talk.mp4","words":true}` |
| list_styles | `{}` or `{"id":"talking-head"}` |
| list_presets | `{}` |
| get_trend_report | `{"id":"report-id"}` |
| get_render_frames | `{}` or `{"which":"preview","count":4,"start":0,"end":1.5,"width":320}` — image of your latest render with output times and its QA; refused for captioned renders without transcript consent |

## Edit
| Tool | Example |
|---|---|
| create_timeline | `{"format":"9:16","style":"talking-head","language":"uz"}` |
| add_clip | `{"file":"talk.mp4","in":12.4,"out":17.9,"index":0}` |
| trim_clip | `{"id":"v_1a2b3c","in":12.6}` |
| move_clip | `{"id":"v_1a2b3c","index":0}`; other tracks `{"id":"t_1a2b3c","start":4.0}` |
| split_clip | `{"id":"v_1a2b3c","at":2.5}` (from clip start) |
| delete_item | `{"id":"v_1a2b3c"}` |
| set_speed | `{"id":"v_1a2b3c","speed":1.25}` or `{"id":"v_1a2b3c","from":1,"to":2}`; `"smooth":true` interpolates slow motion |
| freeze_frame | `{"id":"v_1a2b3c","at":1.2,"duration":1}` |
| set_stabilize | `{"id":"v_1a2b3c","strength":0.5}` (0 = off) |
| set_audio_offset | `{"id":"v_1a2b3c","lead":0.4}` J cut; `{"id":"v_1a2b3c","tail":0.4}` L cut |
| set_chroma_key | `{"id":"o_1a2b3c","color":"#00B140","similarity":0.12,"blend":0.05}`; `"color":null` removes |
| set_transition | `{"id":"v_1a2b3c","type":"fade","duration":0.4}` |
| set_effect | `{"id":"v_1a2b3c","effect":"punch-in"}` |
| set_keyframes | `{"id":"v_1a2b3c","prop":"scale","keys":[{"t":0,"v":1},{"t":2,"v":1.1}]}` |
| set_reframe | `{"id":"v_1a2b3c","mode":"manual","x":0.4,"y":0.5,"fit":"fill"}` |
| set_audio | `{"id":"v_1a2b3c","volume":0.8,"mute":false}` |
| add_text | `{"text":"Uch qadam","start":0,"duration":2.5,"preset":"title","position":"top"}` |
| edit_text | `{"id":"c_1a2b3c","text":"corrected line"}` |
| set_captions | `{"items":[{"start":0.2,"end":1.6,"text":"Salom","words":[{"start":0.2,"end":0.7,"word":"Salom"}]}],"style":"karaoke"}` |
| add_overlay | `{"file":"broll.mp4","in":1,"out":3,"start":6,"layout":"full"}`; image: `{"file":"shot.png","duration":3,"start":6,"layout":"pip-tr"}` |
| add_audio | `{"file":"music.mp3","in":0,"out":30,"start":0,"volume":0.2,"role":"music"}` |
| set_project | `{"style":"saas-demo","caption_style":"clean","target_lufs":-14,"denoise":true,"voice":true,"duck":true}` |
| set_meta | `{"post_caption":"...","cta":"...","cover_time":1.2,"cover_text":"..."}` |
| undo / redo | `{}` — reverts anyone's last edit; never during parallel work |
| request_preview_render | `{}` — headless runs only: records a request; the worker renders later |

set_captions replaces the whole track. Transitions and speed shift later clips, so finish them before captions and titles.
