# Professional workflow
1. Put authorized raw files in input/. Originals are never modified. Use anonymized names if private.
2. Start the studio with `./start.sh` (or `python3 -m studio.cli serve`) and choose files, brief and mode.
3. Modes: local (deterministic assembly, `origin:stage`), Claude (agents edit the timeline through MCP, explicit consent), render (existing timeline). See docs/ARCHITECTURE.md.
4. Claude mode flow: research / audio / trend in parallel → scriptwriter, storyboard → editor → motion, captions, colorist in parallel → copywriter → qa. The worker then renders.
5. Edit the timeline in the browser, render a preview, review it, then render full quality. Report a visual check only when playback was actually watched.
6. Operator approves and publishes manually. Inspect Instagram crop and UI overlays. No auto-upload and no performance guarantee.

## Manual interactive session (development or hands-on editing)
Create or pick a 12-hex job id, then from the project directory:

```bash
export ZIMI_JOB=0123456789ab
export ZIMI_EVENT_FILE="$PWD/projects/$ZIMI_JOB/events.jsonl"   # so hooks record activity
export ZIMI_ALLOW_TRANSCRIPT=0                                   # 1 = transcript text may go to Claude
mkdir -p "projects/$ZIMI_JOB"
claude --agent director --strict-mcp-config --mcp-config '{"mcpServers":{"zimi":{"command":"python3","args":["-m","studio.mcp_server"]}}}'
```

The MCP server inherits these variables. Without `ZIMI_EVENT_FILE` nothing is recorded and edits are attributed as `unverified`. This command has not been run live yet.
