#!/usr/bin/env bash
# Run both local services in one terminal, including from a downloaded ZIP.
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python || ! -x frontend/node_modules/.bin/next || ! -s frontend/.next/BUILD_ID ]]; then
  echo "Run bash setup.sh first." >&2
  exit 1
fi
export PATH="$PWD/.venv/bin:${FFMPEG_FULL_BIN:-/opt/homebrew/opt/ffmpeg-full/bin}:$PATH"
export NEXT_TELEMETRY_DISABLED=1
.venv/bin/python - <<'PY'
import socket
for port in (8000, 3000):
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", port)) == 0:
            raise SystemExit(f"Port {port} is in use. Stop the other server before starting Caption Studio.")
PY
api=""
web=""
stop_servers() {
  if [[ -n "$web" ]]; then kill "$web" 2>/dev/null || true; fi
  if [[ -n "$api" ]]; then kill "$api" 2>/dev/null || true; fi
  wait || true
}
trap stop_servers EXIT
trap 'exit 0' INT TERM HUP
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 &
api=$!
(cd frontend && exec ./node_modules/.bin/next start -H 127.0.0.1 -p 3000) &
web=$!
url="http://127.0.0.1:3000"
ready=false
while kill -0 "$api" 2>/dev/null && kill -0 "$web" 2>/dev/null; do
  if [[ "$ready" == false ]] &&
     curl -fs --max-time 2 "http://127.0.0.1:8000/api/health" >/dev/null &&
     curl -fs --max-time 2 "$url/api/health" >/dev/null; then
    ready=true
    echo "Caption Studio is ready at $url  •  Press Control+C to stop."
  fi
  sleep 1
done
echo "A Caption Studio server stopped. Check the error above." >&2
exit 1
