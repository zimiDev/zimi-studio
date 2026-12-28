# Real agent telemetry

## Sources
- **Hooks** (`.claude/settings.json` → `python3 -m studio.telemetry`): SessionStart, SessionEnd, SubagentStart, SubagentStop, PreToolUse, PostToolUse, PostToolUseFailure, Stop, Notification.
- **MCP edits** (`studio/mcp_server.py`): each successful edit emits `timeline.op` / `timeline.created` with `origin:claude`.
- **Bridge** (`studio/claude_bridge.py`): `claude.requested` (system), `claude.connected`, `agent.delegated`, `claude.result` (claude), read from stream-json.

Stages use `origin:stage`. A UI cursor is an illustration driven by a real event, not a pointer or a view of private reasoning.

## What is recorded
Time, event type, agent type and id, tool name, tool-use id, duration_ms, notification type. For `mcp__zimi__*` tools only: whitelisted arguments, numbers rounded, strings cut to 80 printable characters, `items`/`keys` reduced to counts. Edit events also carry the applied op (including the text placed on the timeline) as written by `timeline.py`.

Never recorded by hooks: prompts, tool responses or errors, transcript paths, `last_assistant_message`, environment, secrets. `claude.result` keeps only subtype, turn count, cost and the number of permission denials. `agent.delegated` keeps the task description cut to 80 characters.

With `ZIMI_EVENT_FILE` set (headless bridge), the hook writes only there, and only if it matches `projects/<12 hex>/events.jsonl` with no symlinked parts. Without it, see "Interactive sessions". It opens with `O_NOFOLLOW`, always exits 0, and needs only the system `python3` (no venv).

## Interactive sessions
`claude` started in the repository root gets the `zimi` server from `.mcp.json`. No job exists when the session starts, so hooks cannot be given a destination. The binding is made through the Claude `session_id` that every hook payload carries:
1. A hook without a binding appends the sanitized record to `projects/.sessions/<session_id>.pending.jsonl` (capped at 256 KB). Actor records go to `projects/.sessions/actors.jsonl` with the `session_id`.
2. The MCP server matches a call to its actor record (see below) and so learns which session it serves. Once it has a current project it writes `projects/.sessions/<session_id>.json` (`{"job": ...}`).
3. From then on hooks append to that project's `events.jsonl`. At binding time the pending records, all really observed by hooks, are moved there with their original times, so they can appear after `timeline.created` in the file.
4. Switching projects rebinds; later events go to the new one. `SessionEnd` removes the session's files; leftovers older than 24 h are deleted at the next `SessionStart`.

A session that never opens a project leaves nothing in any project log. Nothing is synthesized. `transcript.consent` (`origin:system`) records that Claude reported the user's consent; it is Claude's report, not a separate user action.

## Attribution of edits
An MCP server is not told which subagent called it.
1. The PreToolUse hook appends `{tool_use_id, tool, agent_id, agent_type, t}` to `projects/<job>/actors.jsonl` (interactive: `projects/.sessions/actors.jsonl`).
2. On `tools/call`, if `params._meta` contains a key with `toolUseId`, the record with that id is used (`attribution:"meta"`).
3. Otherwise the oldest unused record for the same tool from the last 10 s is used (`attribution:"hook"`).
4. Otherwise the edit is credited to `director`/`main` with `attribution:"unverified"`.

Limits:
- Fallback (3) is a heuristic: if two agents call the same tool at nearly the same moment and calls arrive in a different order than their hooks ran, the two identities can be swapped. The label says `hook` even then.
- A call denied by permissions after its hook ran leaves an unused record for up to 10 s that a later same-tool call could take.
- Consumed records are remembered in memory, per MCP server process.
- Interactive: two Claude sessions in the same folder share the actor file. Exact id matching is unaffected; fallback (3) is restricted to the learned session, but before the first exact match it can pick the other session's record.
- Whether the installed CLI sends the tool-use id in `_meta` has to be confirmed in a live session.

## Sources
https://code.claude.com/docs/en/hooks , /sub-agents , /permissions , /cli-reference (checked 2026-12-28).
