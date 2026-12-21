#!/bin/sh
# Make the volume writable by uid 1000, then drop root and start the app.
set -eu

DATA_DIR="${DATA_DIR:-/data}"
APP_UID=1000
APP_GID=1000

set -- uvicorn app.main:create_app --factory \
  --host 0.0.0.0 --port "${PORT:-8000}" --workers 1 \
  --proxy-headers --forwarded-allow-ips='*'

if [ "$(id -u)" = "0" ]; then
  mkdir -p "$DATA_DIR"
  chown "$APP_UID:$APP_GID" "$DATA_DIR"
  # Only touch files with the wrong owner (fast on a large volume).
  find "$DATA_DIR" -xdev \( ! -user "$APP_UID" -o ! -group "$APP_GID" \) \
    -exec chown -h "$APP_UID:$APP_GID" {} +
  exec setpriv --reuid="$APP_UID" --regid="$APP_GID" --clear-groups \
    --inh-caps=-all --no-new-privs "$@"
fi

exec "$@"
