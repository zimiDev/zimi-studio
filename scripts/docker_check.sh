#!/bin/sh
# Builds the image, starts the editor, renders a real video inside it and checks that it has no way out to the Internet.
set -eu
cd "$(dirname "$0")/.."
cleanup() { docker compose --profile editor logs --tail 40 editor || true; docker compose --profile editor down; }
trap cleanup EXIT
make docker-up
i=0
until curl -fs http://127.0.0.1:8765/api/health; do i=$((i + 1)); [ $i -lt 40 ] || { echo "editor did not start"; exit 1; }; sleep 1; done
echo
JOB=$(curl -fs -H 'Content-Type: application/json' -d '{"lines":["VIDROK","Docker check"],"language":"en","beat":1.2,"quality":"preview"}' \
  http://127.0.0.1:8765/api/motion | python3 -c 'import json,sys; print(json.load(sys.stdin)["job"])')
i=0
while :; do
  STATUS=$(curl -fs "http://127.0.0.1:8765/api/jobs/$JOB" | python3 -c 'import json,sys; print(json.load(sys.stdin)["state"]["status"])')
  case "$STATUS" in done) break ;; failed|cancelled|interrupted) echo "render $STATUS"; cat "projects/$JOB/worker.log"; exit 1 ;; esac
  i=$((i + 1)); [ $i -lt 240 ] || { echo "render timed out"; exit 1; }; sleep 1
done
test -s "output/$JOB.preview.mp4" && echo "rendered output/$JOB.preview.mp4 inside the container"
docker compose --profile editor exec -T editor python - <<'PY'
import os, socket, urllib.request
assert os.getuid() != 0, 'running as root'
try:
    open('/app/studio/x', 'w')
    raise SystemExit('application folder is writable')
except OSError:
    pass
for label, attempt in (('address', lambda: socket.create_connection(('1.1.1.1', 443), timeout=5)),
                       ('name', lambda: urllib.request.urlopen('https://example.com', timeout=5))):
    try:
        attempt()
    except OSError as ex:
        print(f'no egress by {label}: {type(ex).__name__}')
    else:
        raise SystemExit(f'the container reached the Internet by {label}')
PY
echo "PASS: Docker build, start, render, non-root, read-only, no egress"
