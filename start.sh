#!/usr/bin/env bash
#
# Starboard CRM — one-command dev launcher.
# Initializes the SQLite database, then starts the backend API and the
# Next.js frontend together. Ctrl-C stops everything.
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-3000}"

# ── Python environment ────────────────────────────────────────────────────────
if [ -d ".venv" ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
else
  echo "⚠  No .venv found — using the current Python environment."
fi

# ── 1. Database ───────────────────────────────────────────────────────────────
echo "▶ Initializing database..."
python -m api.db.init_db

# ── 2. Backend ────────────────────────────────────────────────────────────────
echo "▶ Starting backend  → http://localhost:${BACKEND_PORT}"
python -m api.server &
BACKEND_PID=$!

# ── 3. Frontend ───────────────────────────────────────────────────────────────
if [ ! -d "frontend/node_modules" ]; then
  echo "▶ Installing frontend dependencies (first run)..."
  (cd frontend && npm install)
fi
echo "▶ Starting frontend → http://localhost:${FRONTEND_PORT}"
(cd frontend && npm run dev) &
FRONTEND_PID=$!

# ── Shutdown ──────────────────────────────────────────────────────────────────
cleanup() {
  echo ""
  echo "▶ Shutting down..."
  kill "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo ""
echo "✓ Starboard CRM is running. Press Ctrl-C to stop."
wait
