#!/usr/bin/env bash
# Friday setup for macOS, from a source checkout. Safe to re-run.
#   scripts/macos/setup.sh              install packages and download the voice and speech models
#   scripts/macos/setup.sh --no-models  packages only (the models download on first run instead)
# (PortAudio comes inside the sounddevice package on macOS, so there is nothing else to install.)
set -euo pipefail
cd "$(dirname "$0")/../.."

if ! command -v uv >/dev/null; then
  echo "Friday uses uv to install Python and its packages. Install it with:"
  echo "  curl -LsSf https://astral.sh/uv/install.sh | sh      (or: brew install uv)"
  echo "then open a new terminal and run this script again."
  exit 1
fi

uv sync
if [ "${1:-}" != "--no-models" ]; then
  uv run python -m friday.assets
fi

cat <<'MSG'

Setup complete. Next:
  scripts/macos/run.sh               start Friday (voice + HUD)
  scripts/macos/run.sh --text        type instead of speak
  scripts/macos/autostart.sh         start Friday when you log in (--remove to undo)

The first time, macOS asks for microphone access: allow it. For the global shortcuts (stop, text bar),
add your terminal (or Friday) in System Settings > Privacy & Security > Accessibility and Input Monitoring.
Add an API key: right-click the HUD > Settings. Or install Ollama for a local model.
MSG
