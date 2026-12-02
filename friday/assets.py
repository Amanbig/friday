"""Download the models Friday needs and create the user config. Run by setup.sh.

    python -m friday.assets
"""
from __future__ import annotations

import re
import urllib.request

from friday.core import config, paths

DEFAULT_VOICE = "en_GB-jenny_dioco-medium"  # female voice, as in the films
VOICE_ID_RE = re.compile(r"^([a-z]{2})_([A-Z]{2})-([a-z0-9_]+)-(x_low|low|medium|high)$")
VOICE_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


def voice_url(voice_id: str, ext: str) -> str:
    """Download URL for a Piper voice id such as 'en_US-lessac-medium'."""
    m = VOICE_ID_RE.match(voice_id)
    if not m:
        raise ValueError(f"'{voice_id}' is not a Piper voice id (example: en_GB-jenny_dioco-medium).")
    lang, country, name, quality = m.groups()
    return f"{VOICE_BASE}/{lang}/{lang}_{country}/{name}/{quality}/{voice_id}.{ext}"


def voice_path(voice_id: str):
    return paths.models_dir() / "piper" / f"{voice_id}.onnx"


def installed_voices() -> list[str]:
    folder = paths.models_dir() / "piper"
    return sorted(p.stem for p in folder.glob("*.onnx") if (folder / f"{p.name}.json").exists()) if folder.exists() else []


def ensure_voice(voice_id: str = DEFAULT_VOICE) -> None:
    """Download a voice if it isn't installed yet. Raises on failure (nothing half-written is kept)."""
    folder = paths.models_dir() / "piper"
    folder.mkdir(parents=True, exist_ok=True)
    for ext in ("onnx", "onnx.json"):
        target = folder / f"{voice_id}.{ext}"
        if target.exists() and target.stat().st_size > 0:
            continue
        print(f"Downloading voice file: {target.name}", flush=True)
        part = target.with_suffix(target.suffix + ".part")
        try:
            urllib.request.urlretrieve(voice_url(voice_id, ext), part)
            part.rename(target)
        finally:
            part.unlink(missing_ok=True)


def whisper_cached(model: str) -> bool:
    """True if this speech model is already on disk (so loading it won't download anything)."""
    try:
        from faster_whisper.utils import download_model

        download_model(model, local_files_only=True)
        return True
    except Exception:
        return False


def ensure_whisper(model: str = "base.en") -> None:
    from faster_whisper import WhisperModel

    print(f"Preparing speech recognition model {model} (downloads on first run)...", flush=True)
    WhisperModel(model, device="cpu", compute_type="int8")


def main() -> None:
    config.ensure_user_files()
    print(f"Config: {paths.config_dir()}\nData:   {paths.data_dir()}")
    voice = config.voice_settings()
    ensure_voice(voice["tts_voice"])
    ensure_whisper(voice["stt_model"])
    print("Models ready.")


if __name__ == "__main__":
    main()
