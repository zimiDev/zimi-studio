# ZIMI Studio — project instructions
This is a local-first video production workspace. Keep it isolated from other repositories, home credentials and private services. Read docs/WORKFLOW.md and use the project skills under .claude/skills.

For "assemble", "montaj qil", "Instagram uchun mosla", use /assemble-reels and delegate relevant project subagents (roster: docs/AGENTS.md). Use only the agents the task needs.

## How projects are edited
- One timeline per job: `projects/<job>/timeline.json`. Agents change it only through the `zimi` MCP tools (skill `timeline-ops`); never edit the JSON by hand. The `studio/` source code may be changed only when the task is development of the studio itself.
- Real agent activity is recorded by hooks and MCP ops (docs/AGENT_TELEMETRY.md). Never write simulated activity, and never present deterministic stages as Claude activity.
- Renders are done by the worker (`studio/worker.py`), not by agents. Do not claim an export exists or passed QA without its report.

## Rules
Use original or user-supplied authorized footage and assets; preserve user input; never fetch protected music or recreate recognizable works. Without supplied audio, keep source audio or silence. No automatic publication. Factual claims must be verified. Trend research needs dated evidence; otherwise label it evergreen guidance. Protect PII, secrets, minors' faces and third-party rights.

All files belong in input/, output/, projects/, library/ and project-relative paths. Do not edit outside this workspace. Do not pass secrets to scripts; do not grant broad filesystem permissions. Use explicit approval for any network-dependent or publishing step. Never install unknown scripts blindly.

Local transcription requires optional faster-whisper. Transcript text is sent to Claude only with explicit consent. No claim of current trends without evidence.
