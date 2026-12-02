#!/usr/bin/env bash
# One-time (and safe to re-run) setup: packages (via uv), voice and speech models.
set -euo pipefail
cd "$(dirname "$0")"

if ! ldconfig -p | grep -q libportaudio; then
  echo "Missing system library: install PortAudio first (Debian/Ubuntu: sudo apt install libportaudio2)"
  exit 1
fi

command -v uv >/dev/null || { echo "uv is required: https://docs.astral.sh/uv/getting-started/installation/"; exit 1; }
uv sync

uv run python -m friday.assets

echo
echo "Setup complete. Next:"
echo "  1. Add an API key: run ./run.sh, right-click the HUD, open Settings."
echo "     (or edit ~/.config/friday/.env; or install Ollama for a local model)"
echo "  2. ./run.sh            # voice + HUD"
echo "     ./run.sh --text     # type instead of speak"
echo "  3. ./install-autostart.sh   # optional: start Friday at login"
