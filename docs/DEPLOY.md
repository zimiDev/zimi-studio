# Deployment

## Native (recommended; required for Claude mode)
Needs Python 3.10+, FFmpeg/ffprobe with libx264 and the `ass`, `xfade`, `drawtext`, `loudnorm` filters, and fonts.
```bash
./start.sh                  # or: make up
./start.sh --port 9000
./start.sh --with-whisper   # installs faster-whisper into ./.venv (needs network)
```
Open the printed `http://127.0.0.1:8765`. The script creates `./.venv` if it can and the data folders. A very new
Python may lack faster-whisper wheels; use an older Python 3 for `.venv` in that case.

## Docker (local editor without Claude)
Claude mode is **not** available in the container: no CLI and no credentials are mounted, by design.
```bash
mkdir -p input output projects library/brands library/templates library/trends
docker compose --profile editor up --build -d editor    # or: make docker-up
docker compose --profile editor down                    # or: make docker-down
docker compose run --rm renderer styles                 # offline one-shot CLI, no network
```
The mounted folders must be writable by uid 1000. Limits: `ZIMI_MEM` (4g), `ZIMI_CPUS` (4), `ZIMI_TMP` (1g).

The base image is `python:3.12-slim` by tag; pin its digest after pulling it if you need reproducible builds.
The `Ubuntu` font named by some presets is not in Debian main, so the renderer's fallback font is used there.

### Optional transcription in the container
```bash
WITH_WHISPER=1 docker compose build
# Explicit, one-time model download WITH network access, stored in library/.models:
docker run --rm -v "$PWD/library:/app/library" --entrypoint python zimi-studio-pro:local \
  -c "from faster_whisper import WhisperModel; WhisperModel('small')"
```
The editor itself cannot download models (no egress).

## Verification the operator must run
Docker files have been checked statically only (`docker compose config` and `scripts/security_check.py`).
Build and runtime have **not** been tested.
```bash
docker compose --profile editor up --build -d editor
curl -fsS http://127.0.0.1:8765/api/health                 # must succeed
docker compose ps                                          # editor becomes "healthy"
ss -ltn | grep 8765                                        # 127.0.0.1 only
docker compose exec editor id                              # uid=1000
# No egress: BOTH commands must fail.
docker compose exec editor python -c "import urllib.request;urllib.request.urlopen('https://example.com',timeout=5)"
docker compose exec editor python -c "import socket;socket.create_connection(('1.1.1.1',443),timeout=5)"
```
The second egress test bypasses DNS, so it checks the network itself. If the published port does not answer on your
Docker version (for example rootless Docker or Docker Desktop), report it; do not switch to host networking.
If the network already exists with other options, run `docker compose --profile editor down` first.
