"""Download the models Friday needs and create the user config. Run by setup.sh.

    python -m friday.assets
"""
from __future__ import annotations

import urllib.request

from friday.core import config, paths

VOICE = "en_GB-alan-medium"
VOICE_URL = f"https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alan/medium/{VOICE}"


def ensure_voice() -> None:
    folder = paths.models_dir() / "piper"
    folder.mkdir(parents=True, exist_ok=True)
    for ext in ("onnx", "onnx.json"):
        target = folder / f"{VOICE}.{ext}"
        if target.exists() and target.stat().st_size > 0:
            continue
        print(f"Downloading voice file: {target.name}", flush=True)
        part = target.with_suffix(target.suffix + ".part")
        urllib.request.urlretrieve(f"{VOICE_URL}.{ext}", part)
        part.rename(target)


def ensure_whisper() -> None:
    from faster_whisper import WhisperModel

    print("Preparing speech recognition model (downloads on first run)...", flush=True)
    WhisperModel("base.en", device="cpu", compute_type="int8")


def main() -> None:
    config.ensure_user_files()
    print(f"Config: {paths.config_dir()}\nData:   {paths.data_dir()}")
    ensure_voice()
    ensure_whisper()
    print("Models ready.")


if __name__ == "__main__":
    main()
