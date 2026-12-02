#!/usr/bin/env bash
# Start Friday when you log in (adds ~/Library/LaunchAgents/com.friday.assistant.plist). --remove undoes it.
# Same as Settings > Interface > "Start Friday when I log in".
cd "$(dirname "$0")/../.." || exit 1
[ -x .venv/bin/python ] || { echo "Run scripts/macos/setup.sh first."; exit 1; }
if [ "${1:-}" = "--remove" ]; then
  exec .venv/bin/python -m friday --remove-autostart
fi
exec .venv/bin/python -m friday --install-autostart
