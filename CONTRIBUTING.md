# Contributing to ZIMI Studio

Thanks for helping. Keep changes small and focused.

## Development setup
You need Linux or macOS, Python 3.10+ and FFmpeg (see README). There is nothing to build.
```bash
./start.sh --dry-run    # print the bind address; changes nothing
./start.sh              # create .venv and serve http://127.0.0.1:8765
make test               # unit and integration tests (real FFmpeg, takes a few minutes)
make test-browser       # browser end-to-end test; needs Google Chrome
make security-check     # static checks: Docker files, ignore rules, common secret patterns
```
The GitHub workflow runs the unit and integration tests only.

## Code rules
From [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), which is the module contract. Change a signature there first, then in code.

1. **Standard library and FFmpeg only.** Python 3.10+. `faster-whisper` is the one optional dependency. No build step for the web UI.
2. **Every edit goes through `timeline.apply_op`**, whether it comes from the browser, an agent or the local pipeline. Never write `timeline.json` directly.
3. **Honest telemetry.** `origin` is `claude`, `stage`, `user` or `system`. Never synthesize `claude` events or present deterministic stages as agent activity.
4. **Local-first and private.** No network access by default; network use needs explicit consent.
5. **Recoverable.** Job state is on disk; rendered segments are cached by content hash.

Also: MCP tools never accept filesystem paths; never fetch music or third-party footage; tests use synthetic media.

## Adding a style
1. Add a row to `ROWS` in `studio/catalog.py`.
2. Check its render parameters in `_style_preset` in `studio/presets.py`. Every style must render differently from the others.
3. Run `python3 scripts/gen_style_skills.py` to generate its skill (`--check` detects drift). Do not edit `style-*` skills by hand.
4. Update the style and skill counts in the tests and docs, then run `make test`.

## Adding an effect
1. Add `(id, label, description)` to `_EFFECTS` and its FFmpeg filter to `effect_filter` (or `motion_filter`) in `studio/presets.py`.
2. The filter must keep the frame size and use no external assets.
3. Run `make test`; the render tests render every effect.

## Adding an agent skill or agent
1. Create `.claude/skills/<name>/SKILL.md` with `name` and `description` frontmatter.
2. Reference it from the agents that need it (`skills:` in `.claude/agents/<agent>.md`). List tools explicitly; do not give agents shell, file or web tools.
3. Update the counts in `tests/test_agents.py` and [docs/AGENTS.md](docs/AGENTS.md), then run `make test`.

## Pull request checklist
- [ ] `make test` passes
- [ ] `make security-check` passes
- [ ] `make test-browser` run if the web UI changed (or say it was not)
- [ ] Docs updated; anything not verified is stated as such
- [ ] No media, `projects/` data, secrets or personal information committed
- [ ] You have the right to contribute the code under the MIT license
