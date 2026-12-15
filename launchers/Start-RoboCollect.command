#!/usr/bin/env bash
set -euo pipefail
echo "Starting RoboCollect Station (http://127.0.0.1:8764)..."
if command -v uv >/dev/null 2>&1; then
  exec uv run --with "robocollect-station[web]" robocollect serve
elif command -v robocollect >/dev/null 2>&1; then
  exec robocollect serve
else
  echo "Install first: pip install 'robocollect-station[web]'"
  exit 1
fi
