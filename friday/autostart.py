"""Start Friday automatically when the user logs in (Linux, macOS and Windows)."""
from __future__ import annotations

import os
import plistlib
import sys
from pathlib import Path

LABEL = "com.friday.assistant"
RUN_VALUE = "Friday"
WINDOWS_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def launch_command() -> list[str]:
    """How to start this install: the packaged executable, or the current Python running the module."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    python = Path(sys.executable)
    if sys.platform == "win32" and python.name.lower() == "python.exe":
        windowless = python.with_name("pythonw.exe")  # starts without a console window at every login
        if windowless.exists():
            python = windowless
    return [str(python), "-m", "friday"]


# ---- Linux: XDG autostart entry ----------------------------------------------
def _linux_entry() -> Path:
    root = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(root) / "autostart" / "friday.desktop"


def _desktop_quote(arg: str) -> str:
    if not any(c in arg for c in ' \t"\'\\$`<>~|&;*?#()'):
        return arg
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`") + '"'


def desktop_entry(command: list[str]) -> str:
    return (
        "[Desktop Entry]\nType=Application\nName=Friday\nComment=Voice assistant\n"
        f"Exec={' '.join(_desktop_quote(a) for a in command)}\n"
        "Terminal=false\nX-GNOME-Autostart-enabled=true\n"
    )


# ---- macOS: LaunchAgent -----------------------------------------------------------
def _mac_entry() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def launch_agent(command: list[str]) -> bytes:
    return plistlib.dumps({"Label": LABEL, "ProgramArguments": command, "RunAtLoad": True, "KeepAlive": False})


# ---- Windows: registry Run key ------------------------------------------------------
def windows_command(command: list[str]) -> str:
    return " ".join(f'"{a}"' if " " in a else a for a in command)


def is_enabled() -> bool:
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS_RUN_KEY) as key:
                winreg.QueryValueEx(key, RUN_VALUE)
            return True
        entry = _mac_entry() if sys.platform == "darwin" else _linux_entry()
        return entry.exists()
    except OSError:
        return False


def set_enabled(enabled: bool) -> None:
    """Turn start-at-login on or off. Raises OSError if the system refuses."""
    command = launch_command()
    if sys.platform == "win32":
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, WINDOWS_RUN_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, windows_command(command))
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
        return
    entry = _mac_entry() if sys.platform == "darwin" else _linux_entry()
    if not enabled:
        entry.unlink(missing_ok=True)
        return
    entry.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        entry.write_bytes(launch_agent(command))
    else:
        entry.write_text(desktop_entry(command), encoding="utf-8")
