#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
python3 scripts/install-finder.py
exec docker compose -f compose.web.yaml -f compose.watch.yaml up --build --watch
