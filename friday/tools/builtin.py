"""Built-in tools. Importing this module registers them."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import psutil
from send2trash import send2trash

from friday.core.permissions import authorize, classify_command
from friday.core.tools import tool

MAX_OUTPUT = 3000


def _clip(text: str) -> str:
    return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + "\n...[truncated]"


def _path(p: str) -> Path:
    return Path(os.path.expanduser(p)).resolve()


@tool
def get_time() -> str:
    """Get the current date and time."""
    return time.strftime("%A, %d %B %Y, %H:%M")


@tool
def system_info() -> str:
    """Get CPU load, memory, disk usage and battery status."""
    mem, disk = psutil.virtual_memory(), shutil.disk_usage(Path.home().anchor or "/")
    parts = [
        f"CPU {psutil.cpu_percent(interval=0.3)}%",
        f"RAM {mem.percent}% of {mem.total // 2**30} GB",
        f"Disk {disk.used * 100 // disk.total}% of {disk.total // 2**30} GB",
    ]
    battery = psutil.sensors_battery()
    if battery:
        parts.append(f"Battery {battery.percent:.0f}%{' charging' if battery.power_plugged else ''}")
    return ", ".join(parts)


@tool
def run_shell(command: str, timeout: int = 30) -> str:
    """Run a shell command and return its output. Read-only commands run directly; others ask the user first."""
    level = classify_command(command)
    if level == "blocked":
        authorize(command, "blocked")
        return "Refused: that command is too dangerous to run."
    if not authorize(f"run the command {command}", level):
        return "The user declined."
    try:
        proc = subprocess.run(
            command, shell=True, capture_output=True, text=True,
            timeout=min(max(timeout, 1), 300), cwd=Path.home(),
        )
    except subprocess.TimeoutExpired:
        return f"Command timed out after {timeout}s."
    out = (proc.stdout + proc.stderr).strip()
    return _clip(f"exit {proc.returncode}\n{out}" if proc.returncode else out or "Done (no output).")


@tool
def open_app(name: str) -> str:
    """Launch a desktop application by name, e.g. 'firefox', 'terminal', 'calculator'."""
    if not re.fullmatch(r"[\w.+ -]{1,60}", name):
        return "Invalid application name."
    try:
        if sys.platform == "win32":
            os.startfile(name)  # resolves App Paths entries and anything on PATH
            return f"Launched {name}."
        if sys.platform == "darwin":
            result = subprocess.run(["open", "-a", name], capture_output=True, text=True)
            return f"Launched {name}." if result.returncode == 0 else f"Could not find an application called {name}."
    except OSError:
        return f"Could not launch {name}."
    exe = shutil.which(name.lower().replace(" ", "-")) or shutil.which(name.split()[0].lower())
    if exe:
        cmd = [exe]
    elif shutil.which("gtk-launch"):
        cmd = ["gtk-launch", name.lower().replace(" ", "-")]
    else:
        return f"Could not find an application called {name}."
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    time.sleep(0.6)
    if proc.poll() not in (None, 0):
        return f"Could not launch {name}."
    return f"Launched {name}."


@tool
def open_url(url: str) -> str:
    """Open a web address in the default browser."""
    if not re.match(r"https?://", url):
        url = "https://" + url
    return f"Opened {url}." if webbrowser.open(url) else f"Could not open {url}."


@tool
def list_dir(path: str = "~") -> str:
    """List files and folders in a directory."""
    p = _path(path)
    if not p.is_dir():
        return f"{p} is not a directory."
    entries = sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
    return _clip("\n".join(e.name + ("/" if e.is_dir() else "") for e in entries[:200]) or "(empty)")


@tool
def read_file(path: str) -> str:
    """Read the text contents of a file."""
    p = _path(path)
    if any(part in (".ssh", ".gnupg") for part in p.parts) and not authorize(f"read {p}"):
        return "The user declined."
    if not p.is_file():
        return f"{p} is not a file."
    return _clip(p.read_text(errors="replace"))


@tool
def write_file(path: str, content: str) -> str:
    """Create or overwrite a text file. Overwriting an existing file asks the user first."""
    p = _path(path)
    if p.exists() and not authorize(f"overwrite {p}"):
        return "The user declined."
    if not p.exists() and not str(p).startswith(str(Path.home())) and not authorize(f"create {p}"):
        return "The user declined."
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    return f"Wrote {len(content)} characters to {p}."


@tool
def trash_path(path: str) -> str:
    """Move a file or folder to the trash (recoverable). Always asks the user first."""
    p = _path(path)
    if not p.exists():
        return f"{p} does not exist."
    if p == Path.home() or p == Path("/"):
        authorize(str(p), "blocked")
        return "Refused."
    if not authorize(f"move {p.name} to the trash"):
        return "The user declined."
    try:
        send2trash(str(p))
    except Exception as exc:  # no trash on this system, permission denied...
        return f"Failed: {exc}"
    return f"Moved {p} to the trash."


@tool
def set_volume(percent: int) -> str:
    """Set the system output volume from 0 to 100."""
    percent = max(0, min(100, int(percent)))
    try:
        if sys.platform == "win32":
            from pycaw.pycaw import AudioUtilities

            AudioUtilities.GetSpeakers().EndpointVolume.SetMasterVolumeLevelScalar(percent / 100, None)
            return f"Volume set to {percent}%."
        if sys.platform == "darwin":
            cmd = ["osascript", "-e", f"set volume output volume {percent}"]
        elif shutil.which("pactl"):
            cmd = ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{percent}%"]
        elif shutil.which("amixer"):
            cmd = ["amixer", "-q", "sset", "Master", f"{percent}%"]
        else:
            return "I can't change the volume: neither pactl nor amixer is installed."
        result = subprocess.run(cmd, capture_output=True, text=True)
    except Exception as exc:
        return f"Failed: {exc}"
    return f"Volume set to {percent}%." if result.returncode == 0 else f"Failed: {result.stderr.strip()}"
