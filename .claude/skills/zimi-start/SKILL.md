---
name: zimi-start
description: "Use when the user only says start, boshla, hi, help, 'what can you do' or 'nima qila olasan': show the media in input/, explain the three modes and ask what to make."
---

# Start a session
Answer in the user's language, in plain words. Do not create a project or render anything yet.

1. `mcp__zimi__list_media` for what is in `input/` (works before any project). If it is empty, say they can copy video, image or music files into the `input/` folder, or make a text-only video with no files at all.
2. `mcp__zimi__list_projects` only to mention unfinished or recent work.
3. Explain the three modes:
   - **Motion**: a poster-style animated text video from a few short lines. No footage needed.
   - **Reel from your videos**: the agents pick the best moments, cut, reframe to 9:16, add titles and, if the user allows transcript use, captions.
   - **Studio view**: the browser editor, where the user watches the agents' edits live and can change anything by hand (`mcp__zimi__studio_url`; it needs `./start.sh` running).
4. Ask what to make: which files or which lines, length, format (9:16, 16:9, 1:1) and the language of the text.
