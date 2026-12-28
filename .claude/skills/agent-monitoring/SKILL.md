---
name: agent-monitoring
description: "How real agent activity reaches the editor. Use when reporting progress or debugging telemetry."
---

Activity is recorded automatically by Claude Code hooks (`python3 -m studio.telemetry`) and by timeline edits made through `mcp__zimi__*` tools. Do not write progress events yourself and never describe work that did not happen. Renderer and analysis stages are `origin:stage`, not agents. Animated cursors are an illustration of real events, not a physical pointer. See docs/AGENT_TELEMETRY.md.
