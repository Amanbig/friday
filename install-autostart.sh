#!/usr/bin/env bash
# Start Friday at login. Use --remove to undo. (Same as Settings > Interface > Start at login.)
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "Run ./setup.sh first."; exit 1; }
if [ "${1:-}" = "--remove" ]; then
  exec .venv/bin/python -m friday --remove-autostart
fi
exec .venv/bin/python -m friday --install-autostart
