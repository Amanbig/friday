#!/usr/bin/env bash
# Start Friday on macOS. Extra arguments go to Friday, e.g. --text, --mute, --no-overlay (see --help).
cd "$(dirname "$0")/../.." || exit 1
[ -x .venv/bin/python ] || { echo "Run scripts/macos/setup.sh first."; exit 1; }
exec .venv/bin/python -m friday "$@"
