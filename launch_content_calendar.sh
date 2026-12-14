#!/bin/bash
# Launch Content Calendar as a standalone app window, starting the server if needed.
set -e
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"
HOST="${CONTENT_HOST:-127.0.0.1}"
PORT="${CONTENT_PORT:-5050}"
LOG_DIR="${CONTENT_LOG_DIR:-/tmp}"
URL="http://${HOST}:${PORT}/"
PROFILE_DIR="${CONTENT_APP_PROFILE:-$HOME/.local/share/content-calendar/chrome-profile}"
MODE="app"
if [ "${1:-}" = "--browser" ]; then
  MODE="browser"
fi

if ! curl -fsS -o /dev/null --max-time 1 "$URL" 2>/dev/null; then
  mkdir -p "$LOG_DIR"
  nohup python3 app.py > "$LOG_DIR/content_calendar.log" 2>&1 &
  for _ in $(seq 1 40); do
    if curl -fsS -o /dev/null --max-time 1 "$URL" 2>/dev/null; then break; fi
    sleep 0.2
  done
fi

if [ "$MODE" = "browser" ]; then
  xdg-open "$URL" >/dev/null 2>&1 || true
  exit 0
fi

mkdir -p "$PROFILE_DIR"
for browser in google-chrome google-chrome-stable chromium chromium-browser; do
  if command -v "$browser" >/dev/null 2>&1; then
    exec "$browser" \
      --user-data-dir="$PROFILE_DIR" \
      --no-first-run \
      --no-default-browser-check \
      "--app=$URL" \
      "--class=Content Calendar" >/dev/null 2>&1
  fi
done

xdg-open "$URL" >/dev/null 2>&1 || true
exit 0
