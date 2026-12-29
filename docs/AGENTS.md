# Agents and skills

## Agents (15)
Claude Code's `color` field accepts named colors only (red, blue, green, yellow, purple, orange, pink, cyan); "UI hex" is the editor palette, matched by agent name. Tool names are short forms of `mcp__zimi__*` (except `Agent`).

| Agent | Model | Claude color | UI hex | Tools |
|---|---|---|---|---|
| director | opus | green | #68e0c6 | Agent, get_project, get_timeline, list_media, get_analysis, get_frames, get_scene_frames, get_render_frames, get_transcript, get_trend_report, list_styles, list_presets, create_timeline, set_project, set_meta, undo, request_preview_render, list_projects, create_project, open_project, render, job_status, get_outputs, studio_url, get_footage_report |
| research | haiku | blue | #90beff | get_project, get_timeline, list_media, get_analysis, get_scene_frames, get_transcript, get_footage_report, sync_clips |
| trend | haiku | orange | #eab67f | get_trend_report, list_styles |
| scriptwriter | sonnet | purple | #cd9bff | get_project, get_timeline, list_media, get_analysis, get_frames, get_scene_frames, get_transcript |
| storyboard | sonnet | pink | #f9a4c2 | get_project, get_timeline, list_media, get_analysis, get_frames, get_scene_frames, get_transcript, list_styles, generate_motion_scenes |
| editor | sonnet | blue | #80c6ff | get_project, get_timeline, list_media, get_analysis, get_frames, get_scene_frames, get_render_frames, get_transcript, list_presets, list_styles, create_timeline, add_clip, trim_clip, move_clip, split_clip, delete_item, set_speed, set_transition, set_reframe, add_overlay, set_project, undo, redo, freeze_frame, set_stabilize, set_audio_offset, sync_clips, get_footage_report |
| visual | sonnet | green | #c6e796 | get_project, get_timeline, list_media, get_analysis, get_frames, get_scene_frames, get_render_frames, list_presets, set_reframe, set_keyframes, add_overlay, delete_item, set_stabilize, set_chroma_key |
| motion | sonnet | yellow | #f1c46b | get_project, get_timeline, list_media, get_render_frames, list_styles, list_presets, add_text, edit_text, delete_item, set_keyframes, set_effect, generate_motion_scenes |
| colorist | sonnet | red | #f5a08b | get_project, get_timeline, list_media, get_frames, get_scene_frames, get_render_frames, list_styles, list_presets, set_effect, set_project |
| audio | sonnet | cyan | #a4dfd6 | get_project, get_timeline, list_media, get_analysis, set_audio, add_audio, delete_item, set_project, set_audio_offset |
| captions | sonnet | yellow | #e7d59a | get_project, get_timeline, list_media, get_render_frames, get_transcript, list_styles, list_presets, set_captions, edit_text |
| copywriter | sonnet | purple | #d9b8ff (new) | get_project, get_timeline, list_media, get_render_frames, get_transcript, set_meta |
| brand | haiku | pink | #ffb3d1 (new) | get_project, get_timeline, list_media, get_render_frames, list_presets, set_project, add_text, edit_text |
| qa | opus | blue | #b4c3ff | get_project, get_timeline, list_media, get_analysis, get_frames, get_scene_frames, get_render_frames, get_transcript, list_presets |
| renderer | haiku | cyan | #71c4f7 | get_project, request_preview_render, render, job_status, get_outputs |

### What each one does
- **director:** intent, story arc, delegation, review loop, final call.
- **research:** logs the footage for the director.
- **trend:** dated trend evidence, else "evergreen guidance".
- **scriptwriter:** truthful hook and narrative order.
- **storyboard:** looks at footage, writes the beat sheet.
- **editor:** the cut: order, timing, speed, transitions.
- **visual:** framing, keyframed reframe, safe areas, supplied B-roll.
- **motion:** titles, punch-ins, movement with restraint.
- **colorist:** one consistent look, skin tones, small-screen contrast.
- **audio:** speech clarity, cut joins, ducking, loudness, supplied music/sfx.
- **captions:** timed, highlighted captions (consent only).
- **copywriter:** hook, post caption, CTA, cover (honest claims only).
- **brand:** brand kit consistency.
- **qa:** scores the render, returns timed fixes.
- **renderer:** preview first, full only after QA approval.

## Workflow
```
brief -> director: intent + arc
  look: research | audio | trend
  plan: scriptwriter, storyboard  -> beat sheet (no edit before it)
  cut:  editor
  pass: visual | colorist | brand
  pass: motion | captions  -> copywriter
  render preview -> qa (get_render_frames + QA report)
        ^                 |
        |  timed fixes    | FAIL (max 2 loops)
        +---- owner <-----+
                          | PASS -> render full -> report
```
Headless (bridge) runs have no `render` tool: qa reviews only the timeline and source frames, the verdict is NOT VERIFIED, and the worker renders afterwards. The render review loop needs an interactive session.

## QA rubric
Each 0-5: hook (first 1.5 s), story clarity without sound, pace/retention, framing, text legibility and safe areas (top 14 %, bottom 22 %), audio (clicks, chops, levels), technical QA report. PASS only if every item is at least 3 and the average at least 4. Otherwise fixes with timeline times go back to the director; after 2 revision loops the remaining weaknesses are reported. Frames are stills: motion, sync and sound stay unverified.

## Models and cost
- **opus:** director and qa (judgement and vision). **sonnet:** storyboard, editor, scriptwriter, visual, motion, colorist, audio, captions, copywriter. **haiku:** research, trend, brand, renderer.
- Opus costs several times more per token than sonnet, and every contact sheet is an image (more with larger `count`/`width`). Up to two revision loops repeat render and qa. Expect a clearly higher cost per job than v0.3; it has not been measured in a live run.
- The bridge's limits are unchanged (`--max-budget-usd` 3 by default, 40 main turns); a full run may hit them.
- A director `model` applies only with `claude --agent director`. The bridge and a plain session use the session's own model.

## Design decisions
- **Director is the main session, not a subagent.** The bridge appends `director.md` to the system prompt and denies `Agent(director)` and the built-in agents. `claude --agent director` uses the same file interactively. In headless runs the main session technically has every zimi tool, because permission rules are session-wide; the director's `tools` list is enforced only with `--agent`.
- Subagents get an explicit tool list; analysts (research, trend, qa) cannot edit; agents that judge the picture get `get_render_frames`. They do not get `Agent`, so they cannot spawn further agents.
- **copywriter (new):** post caption, CTA and cover text need the finished timeline and a different rulebook (claim grounding) than hook selection, and can then be the only writer of meta.
- **brand (new):** applying a brand kit is conditional and narrow; kept separate so visual/motion do not guess brand ids. It runs only when a brand id is supplied.
- **renderer:** kept but rarely used. The worker renders; the agent can only queue a preview request.
- Ownership by field (editor: timings, speed, transitions; visual: framing, overlays; motion: text, scale keyframes, movement effects; colorist: look effects; captions; audio; copywriter: meta) keeps parallel phases from overwriting each other. `timeline.apply_op` also takes a file lock, so edits from several processes (browser, worker, MCP servers) are applied one after another and none is lost.
- No web access, shell or file tools for any agent in headless runs.

## Skills (92)
v0.2 had 79 (58 style + 21 workflow). v0.3 adds 9: timeline-ops, silence-removal, smart-reframe, audio-mastering, animated-subtitles, broll-placement, speed-ramps, brand-kit, social-copy.
Style skills are generated: `python3 scripts/gen_style_skills.py` (`--check` to detect drift).

Editor handbooks added for the agents: `editing-craft`, `review-loop` (plus `motion-poster`, `zimi-start`).
Workflow (34): agent-monitoring, animated-subtitles, assemble-reels, audio-cleanup, audio-mastering, brand-consistency, brand-kit, broll-placement, caption-writing, clip-selection, color-grade, cover-design, creative-variants, editing-craft, export-qa, hook-design, instagram-reels, local-security, motion-design, motion-poster, raw-ingest, retention-review, review-loop, rights-review, silence-removal, smart-reframe, social-copy, speed-ramps, storyboard, subtitle-timing, timeline-ops, transcript-analysis, trend-intelligence, zimi-start.

Style (58): ai-workflow, announcement, app-walkthrough, architecture-tour, before-after, behind-scenes, case-study, challenge-recap, cinematic-launch, comic-panels, community-recap, comparison, course-promo, day-in-life, developer-build, diagram-motion, documentary, editorial-magazine, educational-explainer, event-recap, faq, fashion-lookbook, fast-cut-reel, feature-drop, fitness-technique, food-process, founder-story, glass-interface, kinetic-type, language-lesson, lofi-authentic, logo-reveal, loop-reel, micro-lesson, minimal-product, myth-vs-fact, news-brief, offer-explainer, office-tour, paper-collage, pixel-retro, podcast-highlights, podcast-intro, poster-motion, premium-luxury, product-unboxing, reaction-commentary, recipe-quick, recruitment, saas-demo, sports-highlight, storytime, talking-head, testimonial, travel-story, tutorial-steps, ugc-review, vlog-montage.
