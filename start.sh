#!/bin/sh
# ZIMI Studio Pro: one-command native startup. Binds 127.0.0.1 unless explicitly exposed.
set -eu
cd "$(dirname "$0")"

usage() {
  cat <<USAGE
Usage: ./start.sh [--port N] [--with-whisper] [--dry-run] [--host ADDR] [--expose]
  --with-whisper  install requirements-optional.txt into ./.venv (needs network)
  --dry-run       print the resolved bind address and exit; changes nothing
  --expose        allow a non-loopback bind; also requires ZIMI_ALLOW_LAN=1
  The server prints its URL once it is listening.
USAGE
}

PORT=8765 HOST="" EXPOSE=0 WHISPER=0 DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --port) [ $# -ge 2 ] || { usage >&2; exit 2; }; PORT=$2; shift 2 ;;
    --host) [ $# -ge 2 ] || { usage >&2; exit 2; }; HOST=$2; shift 2 ;;
    --expose) EXPOSE=1; shift ;;
    --with-whisper) WHISPER=1; shift ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done
case "$PORT" in ''|*[!0-9]*) echo "Invalid port: $PORT" >&2; exit 2 ;; esac
[ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] || { echo "Invalid port: $PORT" >&2; exit 2; }

if [ -z "$HOST" ]; then
  if [ "$EXPOSE" = 1 ]; then HOST=0.0.0.0; else HOST=127.0.0.1; fi
fi
case "$HOST" in
  127.0.0.1|localhost) LOOPBACK=1 ;;
  *) LOOPBACK=0 ;;
esac
if [ "$LOOPBACK" = 0 ]; then
  if [ "$EXPOSE" != 1 ] || [ "${ZIMI_ALLOW_LAN:-0}" != 1 ]; then
    echo "Refusing to bind $HOST: LAN exposure needs both --expose and ZIMI_ALLOW_LAN=1." >&2
    exit 2
  fi
  echo "WARNING: binding $HOST. There is no authentication; anyone who can reach this port may control the editor." >&2
fi
# The container switch must never widen a native bind.
unset ZIMI_CONTAINER

if [ "$DRY" = 1 ]; then
  echo "bind=$HOST port=$PORT"
  exit 0
fi

for cmd in python3 ffmpeg ffprobe; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "Missing required command: $cmd" >&2; exit 1; }
done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "Python 3.10 or newer is required" >&2; exit 1; }
ENCODERS=$(ffmpeg -hide_banner -encoders 2>/dev/null)
FILTERS=$(ffmpeg -hide_banner -filters 2>/dev/null)
echo "$ENCODERS" | grep -qw libx264 || { echo "FFmpeg lacks the libx264 encoder" >&2; exit 1; }
for f in ass xfade drawtext loudnorm; do
  echo "$FILTERS" | awk -v f="$f" '$2 == f {found=1} END {exit !found}' || { echo "FFmpeg lacks the '$f' filter" >&2; exit 1; }
done

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv || { echo "Could not create .venv (install python3-venv); using system python3." >&2; rm -rf .venv; }
fi
PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python

if [ "$WHISPER" = 1 ]; then
  [ "$PY" != python3 ] || { echo "--with-whisper needs a working .venv" >&2; exit 1; }
  echo "NOTICE: --with-whisper downloads Python packages from the Internet now; the speech model downloads on first use."
  "$PY" -m pip install -r requirements-optional.txt
fi

mkdir -p input output projects library/brands library/templates library/trends

if [ "$LOOPBACK" = 1 ]; then
  exec "$PY" -m studio.cli serve --port "$PORT"
fi
"$PY" -m studio.cli serve --help | grep -q -- --host || { echo "This build of the server has no --host option; LAN exposure is unavailable." >&2; exit 1; }
exec "$PY" -m studio.cli serve --host "$HOST" --port "$PORT"
