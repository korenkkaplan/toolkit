#!/bin/bash
# Run from any directory with: bash path/to/scripts/dev-mac.sh
set -eu
cd "$(dirname "$0")/.."
helper_pid=""
cleanup() {
  if [[ -n "$helper_pid" ]]; then kill "$helper_pid" 2>/dev/null || true; fi
}
trap cleanup EXIT
if ! lsof -nP -iTCP:18756 -sTCP:LISTEN >/dev/null 2>&1; then
  python3 web/finder_helper.py &
  helper_pid=$!
  sleep 0.4
  kill -0 "$helper_pid" || { echo "Finder helper failed to start."; exit 1; }
fi
docker compose -f compose.web.yaml -f compose.watch.yaml up --build --watch
