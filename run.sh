#!/usr/bin/env bash
# Start Friday. Extra arguments go to `python -m friday`. API keys are read from ~/.config/friday/.env.
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "Run ./setup.sh first."; exit 1; }
exec .venv/bin/python -m friday "$@"
