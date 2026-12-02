"""Audio device lookup (microphone and speakers), shared by voice input and output."""
from __future__ import annotations

from typing import Literal

Kind = Literal["input", "output"]


def list_devices(kind: Kind) -> list[str]:
    """Names of devices that can record (input) or play (output). Empty if audio isn't available."""
    try:
        import sounddevice as sd

        names: list[str] = []
        for d in sd.query_devices():
            if d[f"max_{kind}_channels"] > 0 and d["name"] not in names:
                names.append(d["name"])
        return names
    except Exception:
        return []


def resolve(name: str, kind: Kind) -> int | None:
    """Device index for a saved name, or None for the system default (also when it isn't plugged in)."""
    if not name:
        return None
    try:
        import sounddevice as sd

        for index, d in enumerate(sd.query_devices()):
            if d["name"] == name and d[f"max_{kind}_channels"] > 0:
                return index
    except Exception:
        pass
    return None
