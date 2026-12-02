#!/usr/bin/env bash
# Start Friday. Loads API keys from .env if present. Extra arguments go to main.py.
cd "$(dirname "$0")"
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi
[ -x .venv/bin/python ] || { echo "Run ./setup.sh first."; exit 1; }
exec .venv/bin/python -m friday "$@"
