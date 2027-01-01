#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

pids=()
cleanup() {
  for pid in "${pids[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

(cd apps/server && exec uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000) &
pids+=("$!")

npm run dev:web &
pids+=("$!")

wait
