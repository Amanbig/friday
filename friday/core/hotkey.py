"""Global hotkeys (X11): the kill switch and the text-bar shortcut.

Both publish events on the bus, so the HUD and the core stay decoupled.
"""
from __future__ import annotations

from friday.core import config, errors, events

_listener = None


def _mapping() -> dict:
    data = config.read_config()
    stop = config.stop_hotkey(data).strip()
    bar = config.ui_settings(data)["text_bar_hotkey"].strip()
    mapping = {}
    if stop:
        mapping[stop] = lambda: events.bus.publish("stop", None)
    if bar and bar != stop:
        mapping[bar] = lambda: events.bus.publish("toggle_text_bar", None)
    return mapping


def start():
    """Start listening in a background thread. Returns the listener, or None if unavailable."""
    global _listener
    try:
        from pynput import keyboard

        listener = keyboard.GlobalHotKeys(_mapping())
        listener.daemon = True
        listener.start()
        _listener = listener
        return listener
    except Exception as exc:  # no X server, missing dependency, Wayland, invalid combo...
        errors.report("hotkeys", f"Global hotkeys are unavailable: {exc}")
        return None


def stop() -> None:
    global _listener
    if _listener is not None:
        try:
            _listener.stop()
        except Exception:
            pass
        _listener = None


def restart():
    """Apply changed hotkeys: stop the current listener and start a new one."""
    global _listener
    if _listener is not None:
        try:
            _listener.stop()
        except Exception:
            pass
        _listener = None
    return start()
