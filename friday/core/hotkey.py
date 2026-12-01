"""Global kill-switch hotkey (X11). Publishes the same `stop` event as the voice command."""
from __future__ import annotations

from friday.core import events

DEFAULT_COMBO = "<ctrl>+<shift>+<f12>"


def _configured_combo() -> str:
    import tomllib

    from friday.core.config import CONFIG_PATH

    try:
        with open(CONFIG_PATH, "rb") as f:
            return tomllib.load(f).get("control", {}).get("stop_hotkey", DEFAULT_COMBO)
    except OSError:
        return DEFAULT_COMBO


def start(combo: str | None = None):
    """Start listening in a background thread. Returns the listener, or None if unavailable."""
    combo = combo or _configured_combo()
    try:
        from pynput import keyboard

        listener = keyboard.GlobalHotKeys({combo: lambda: events.bus.publish("stop", None)})
        listener.daemon = True
        listener.start()
        return listener
    except Exception as exc:  # no X server, missing dependency, Wayland...
        print(f"[hotkey] unavailable: {exc}")
        return None
