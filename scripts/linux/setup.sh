#!/usr/bin/env bash
# Friday setup for Linux, from a source checkout. Safe to re-run.
#   scripts/linux/setup.sh              install packages and download the voice and speech models
#   scripts/linux/setup.sh --no-models  packages only (the models download on first run instead)
set -euo pipefail
cd "$(dirname "$0")/../.."

if ! command -v uv >/dev/null; then
  echo "Friday uses uv to install Python and its packages. Install it with:"
  echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
  echo "then open a new terminal and run this script again."
  exit 1
fi

uv sync

# The real test for PortAudio: can the audio package load it? (Works without ldconfig, which some
# distributions keep out of normal users' PATH.) A missing library is an OSError; any other error means the
# library is there but no sound system is running right now (a server, a CI machine), which is fine for setup.
status=0
uv run python - <<'PY' || status=$?
import sys
try:
    import sounddevice  # noqa: F401
except OSError:
    sys.exit(3)
except Exception as exc:
    print(f"Note: PortAudio is installed, but no sound system is running right now ({str(exc)[:80]}).")
PY
if [ "$status" -eq 3 ]; then
  echo "Friday needs the PortAudio library for the microphone and speakers. Install it with:"
  if command -v apt >/dev/null; then echo "  sudo apt install libportaudio2"
  elif command -v dnf >/dev/null; then echo "  sudo dnf install portaudio"
  elif command -v pacman >/dev/null; then echo "  sudo pacman -S portaudio"
  elif command -v zypper >/dev/null; then echo "  sudo zypper install portaudio"
  else echo "  your package manager's portaudio package"; fi
  echo "then run this script again."
  exit 1
fi

if [ "${1:-}" != "--no-models" ]; then
  uv run python -m friday.assets
fi

if [ "${XDG_SESSION_TYPE:-x11}" = "wayland" ]; then
  echo
  echo "Note: you are on Wayland. The overlay and global shortcuts need an X11 session for now."
fi

cat <<'MSG'

Setup complete. Next:
  scripts/linux/run.sh               start Friday (voice + HUD)
  scripts/linux/run.sh --text        type instead of speak
  scripts/linux/autostart.sh         start Friday when you log in (--remove to undo)
Add an API key: right-click the HUD > Settings. Or install Ollama for a local model.
MSG
