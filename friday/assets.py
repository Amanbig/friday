"""Download the models Friday needs and create the user config. Run by the setup scripts in scripts/.

    python -m friday.assets
"""
from __future__ import annotations

import hashlib
import re
import threading
import urllib.request
from pathlib import Path
from typing import Callable

from friday.core import config, paths

DEFAULT_VOICE = "en_GB-jenny_dioco-medium"  # female voice, as in the films
VOICE_ID_RE = re.compile(r"^([a-z]{2})_([A-Z]{2})-([a-z0-9_]+)-(x_low|low|medium|high)$")
VOICE_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


# Kokoro model files, pinned by checksum so a tampered or truncated download is rejected.
KOKORO_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
KOKORO_FILES = {
    "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
KOKORO_DOWNLOAD_MB = 354

_download_lock = threading.Lock()  # one download at a time; also stops two threads writing the same file


def _report(message: str) -> None:
    """Progress goes to the terminal and the HUD."""
    print(message, flush=True)
    try:
        from friday.core import events

        events.bus.publish("transcript", message)
    except Exception:
        pass


def download(url: str, target: Path, label: str, sha256: str | None = None,
             progress: Callable[[str], None] = _report) -> None:
    """Download to target via a .part file, reporting progress every 10%. Verifies sha256 when given."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as response, open(part, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            done, shown = 0, -1
            while chunk := response.read(1 << 20):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                percent = done * 100 // total if total else -1
                if percent >= 0 and percent // 10 != shown:
                    shown = percent // 10
                    progress(f"Downloading {label}... {percent}% of {total // 1_000_000} MB")
        if sha256 and digest.hexdigest() != sha256:
            raise OSError(f"{target.name} failed its checksum (download corrupted?). Try again.")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def kokoro_dir() -> Path:
    return paths.models_dir() / "kokoro"


def kokoro_installed() -> bool:
    return all((kokoro_dir() / name).exists() for name in KOKORO_FILES)


def ensure_kokoro() -> tuple[Path, Path]:
    """Download the Kokoro model and voices if needed (about 350 MB, once). Returns their paths."""
    with _download_lock:
        for name, sha in KOKORO_FILES.items():
            target = kokoro_dir() / name
            if not target.exists():
                download(f"{KOKORO_RELEASE}/{name}", target, f"the Kokoro voice ({name})", sha256=sha)
    return kokoro_dir() / "kokoro-v1.0.onnx", kokoro_dir() / "voices-v1.0.bin"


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
    with _download_lock:
        for ext in ("onnx", "onnx.json"):
            target = folder / f"{voice_id}.{ext}"
            if target.exists() and target.stat().st_size > 0:
                continue
            download(voice_url(voice_id, ext), target, f"the voice {voice_id}")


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
    if voice["tts_engine"] == "kokoro":
        ensure_kokoro()
    else:
        ensure_voice(voice["tts_voice"])
    ensure_whisper(voice["stt_model"])
    print("Models ready.")


if __name__ == "__main__":
    main()
