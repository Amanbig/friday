#!/usr/bin/env bash
# One-time (and safe to re-run) setup: packages (via uv), voice and speech models.
set -euo pipefail
cd "$(dirname "$0")"

PIPER_VOICE_URL="https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alan/medium"
PIPER_VOICE="en_GB-alan-medium"

if ! ldconfig -p | grep -q libportaudio; then
  echo "Missing system library: install PortAudio first (Debian/Ubuntu: sudo apt install libportaudio2)"
  exit 1
fi

command -v uv >/dev/null || { echo "uv is required: https://docs.astral.sh/uv/getting-started/installation/"; exit 1; }
uv sync

mkdir -p models/piper
for ext in onnx onnx.json; do
  f="models/piper/${PIPER_VOICE}.${ext}"
  [ -s "$f" ] || { echo "Downloading voice: $f"; curl -fsSL -o "$f" "${PIPER_VOICE_URL}/${PIPER_VOICE}.${ext}"; }
done

echo "Preparing speech recognition model (downloads on first run)..."
uv run python - <<'EOF'
from faster_whisper import WhisperModel
WhisperModel("base.en", device="cpu", compute_type="int8")
print("speech model ready")
EOF

[ -f .env ] || cp .env.example .env
echo
echo "Setup complete. Next:"
echo "  1. Put an API key in .env (or install Ollama for a local model). See config.toml."
echo "  2. ./run.sh            # voice + HUD"
echo "     ./run.sh --text     # type instead of speak"
echo "  3. ./install-autostart.sh   # optional: start Friday at login"
