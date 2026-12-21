#!/bin/sh
# Local dev server with offline fake providers (no AssemblyAI / Anthropic calls, no keys).
#
#   scripts/dev_server.sh            # http://127.0.0.1:8000, password "devpassword"
#   PORT=8001 DEV_PASSWORD=x scripts/dev_server.sh
#   DATA_DIR=/some/dir scripts/dev_server.sh   # keep data between runs (default: a temp dir)
#
# Serves web/dist if it was built (npm run build); otherwise the API only. Never for Railway.
set -eu

if [ -n "${RAILWAY_ENVIRONMENT:-}" ]; then
  echo "dev_server.sh: refusing to run with RAILWAY_ENVIRONMENT set (fake providers)" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-$ROOT/.venv-web/bin/python}"
[ -x "$PY" ] || PY=python3

if [ -z "${DATA_DIR:-}" ]; then
  DATA_DIR="$(mktemp -d "${TMPDIR:-/tmp}/subtitler-dev.XXXXXX")"
  trap 'rm -rf "$DATA_DIR"' EXIT
  trap 'exit 130' INT TERM
fi

DEV_PASSWORD="${DEV_PASSWORD:-devpassword}"
APP_PASSWORD_HASH="$(DEV_PASSWORD="$DEV_PASSWORD" "$PY" -c \
  'import os; from argon2 import PasswordHasher; print(PasswordHasher().hash(os.environ["DEV_PASSWORD"]))')"

export FAKE_PROVIDERS=1 DATA_DIR APP_PASSWORD_HASH
export SESSION_SECRET="${SESSION_SECRET:-dev-only-session-secret-not-for-production-0123456789}"
export ASSEMBLYAI_API_KEY="" ANTHROPIC_API_KEY="" RAILWAY_API_TOKEN=""

echo "dev server: http://127.0.0.1:${PORT:-8000}  password: $DEV_PASSWORD  data: $DATA_DIR" >&2
cd "$ROOT"
# Not exec: the EXIT trap removes the temp data dir when uvicorn stops.
"$PY" -m uvicorn app.main:create_app --factory \
  --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}" --workers 1
