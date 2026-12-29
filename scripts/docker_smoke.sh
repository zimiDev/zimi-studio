#!/usr/bin/env bash
set -euo pipefail
export WITH_WHISPER=0
mkdir -p input output projects library/brands library/templates library/trends
# CI checkout is disposable; container runs as UID 1000, not the runner user.
sudo chown -R 1000:1000 input output projects library
cleanup() { docker compose --profile editor logs --no-color || true; docker compose --profile editor down --remove-orphans || true; }
trap cleanup EXIT
docker compose --profile editor config --quiet
docker compose --profile editor up --build -d editor
for i in $(seq 1 45); do
  if curl -fsS --max-time 3 http://127.0.0.1:8765/api/health > /tmp/zimi-health.json; then break; fi
  sleep 2
done
python -c 'import json; assert isinstance(json.load(open("/tmp/zimi-health.json")),dict)'
docker compose --profile editor port editor 8765 | grep -Fx '127.0.0.1:8765'
id=$(docker compose --profile editor ps -q editor)
test "$(docker inspect --format '{{.Config.User}}' "$id")" = "1000:1000"
test "$(docker inspect --format '{{.HostConfig.ReadonlyRootfs}}' "$id")" = "true"
docker inspect --format '{{json .HostConfig.CapDrop}}' "$id" | grep -q ALL
docker inspect --format '{{json .HostConfig.SecurityOpt}}' "$id" | grep -q no-new-privileges
docker compose --profile editor exec -T editor python -c 'import os; assert os.getuid()==1000; assert not os.path.exists("/var/run/docker.sock")'
# Local-only intent: test two actual outbound paths, not just static flags.
docker compose --profile editor exec -T editor python -c 'import socket; s=socket.socket(); s.settimeout(4); r=s.connect_ex(("1.1.1.1",443)); s.close(); assert r != 0, "unexpected external egress"'
docker compose --profile editor exec -T editor python -c 'import socket; exec("try:\n socket.getaddrinfo(\"example.com\",443)\nexcept socket.gaierror:\n pass\nelse:\n raise AssertionError(\"unexpected external DNS resolution\")")'
# Offline CLI and actual silent synthetic motion render; no music, real credentials or user footage.
docker compose run --rm renderer styles > /tmp/zimi-styles.json
python -c 'import json; assert json.load(open("/tmp/zimi-styles.json"))'
if docker compose run --rm renderer motion --line "Must refuse read-only input" --sound none > /tmp/zimi-ro.log 2>&1; then
  echo "Read-only renderer unexpectedly accepted motion generation" >&2; exit 1
fi
grep -q 'Motion generates clips in input/' /tmp/zimi-ro.log
# Motion generates source clips, so use the writable editor; the renderer re-renders them offline.
docker compose --profile editor exec -T editor python -m studio.cli motion --line "Docker smoke test" --sound none --beat 2.2 --language en --quality preview | tee /tmp/zimi-motion.log
grep -q 'QA: PASS' /tmp/zimi-motion.log
job=$(awk '/^job [a-f0-9]+$/{print $2; exit}' /tmp/zimi-motion.log)
test -n "$job"
docker compose run --rm renderer render "$job" --quality preview | tee /tmp/zimi-render.log
grep -q 'QA: PASS' /tmp/zimi-render.log
# Only assert media actually exists and is independently inspectable on host.
out=$(find output -type f -name '*.mp4' -print -quit)
test -n "$out"
ffprobe -v error -select_streams v:0 -show_entries stream=codec_name,width,height -of json "$out" | python -c 'import json,sys; v=json.load(sys.stdin)["streams"][0]; assert v["width"]>0 and v["height"]>0; print(v)'
echo "Docker editor, loopback binding, isolation probes, offline CLI and silent video render passed"
