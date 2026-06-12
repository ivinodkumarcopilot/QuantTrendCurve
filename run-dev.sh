#!/usr/bin/env bash
# Dev launcher: starts the FastAPI backend, then the Tauri desktop app.
# The Tauri window's frontend talks to the backend at http://127.0.0.1:8000.
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"

echo "→ Starting backend (uvicorn) on :8000"
(
  cd "$ROOT/backend"
  [ -d .venv ] && source .venv/bin/activate
  uvicorn main:app --port 8000
) &
BACKEND_PID=$!

cleanup() { echo "→ Stopping backend"; kill $BACKEND_PID 2>/dev/null || true; }
trap cleanup EXIT

sleep 2
echo "→ Launching Tauri app"
cd "$ROOT"
npm run dev
