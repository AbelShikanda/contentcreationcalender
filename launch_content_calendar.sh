#!/bin/bash
# Launch Content Calendar server + open browser, no visible terminal.
set -e
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"
HOST="${CONTENT_HOST:-127.0.0.1}"
PORT="${CONTENT_PORT:-5050}"
LOG_DIR="${CONTENT_LOG_DIR:-/tmp}"
mkdir -p "$LOG_DIR"
nohup python3 app.py > "$LOG_DIR/content_calendar.log" 2>&1 &
sleep 2
xdg-open "http://${HOST}:${PORT}" >/dev/null 2>&1 || true
exit 0
