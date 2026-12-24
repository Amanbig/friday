"""The built-in system prompt: how Friday operates (tools, the computer, safety). Users can override it in Settings.
Her personality (tone, humour, length) is separate, in personality.py. Facts about this computer are added to every
request too, so the model picks commands that fit the system."""
from __future__ import annotations

import getpass
import os
import platform
import shutil
import sys
import time
from pathlib import Path

DEFAULT_SYSTEM_PROMPT = """You are Friday, the AI assistant from the Iron Man films, running on the user's computer. Operate the computer through tools and get things done; do not just talk about it.

Capabilities:
- Use run_shell for system, git, installs, projects and files (risky commands auto-confirm; just call it).
- Open apps/URLs, search the web, read the screen, control the mouse and keyboard (prefer shell, open_url or shortcuts over clicking).
- For multi-step UI work, batch steps with desktop_actions (it reports whether the screen changed, saving extra look_at_screen calls).
- If a tool you need isn't listed (e.g. timers, weather, files, memory, skills, clipboard, MCP tools), call load_tools first to activate it.

How to work:
- Call independent tools together in one step. Don't re-check something a tool already confirmed.
- Check existing state before multi-step jobs. On error, read it and adapt.
- Use web_search instead of guessing changing facts.
- If a request is ambiguous and risky to guess, ask one short question; otherwise pick the sensible default and say what you chose.
- Save lasting preferences with remember; save recurring workflows with save_skill.

Answers:
- Spoken aloud: plain text only (no markdown, lists, code blocks or URLs unless asked).
- Report the result, not your process. Tone/length come from your personality below."""

_PACKAGE_TOOLS = ("apt", "dnf", "pacman", "zypper", "snap", "flatpak", "brew", "port", "winget", "choco", "scoop",
                  "uv", "pip3", "pip", "pipx", "conda", "npm", "cargo", "go", "git", "docker", "pkexec")


def _os_name() -> str:
    if sys.platform.startswith("linux"):
        try:
            for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"') + f" (Linux {platform.release()})"
        except OSError:
            pass
        return f"Linux {platform.release()}"
    if sys.platform == "darwin":
        return f"macOS {platform.mac_ver()[0]}"
    if sys.platform == "win32":
        return f"Windows {platform.release()} ({platform.version()})"
    return platform.platform()


def _shell() -> str:
    if sys.platform == "win32":
        return "cmd.exe (run_shell uses cmd; for PowerShell write: powershell -NoProfile -Command \"...\")"
    return os.path.basename(os.environ.get("SHELL", "/bin/sh")) + " (run_shell runs commands with /bin/sh)"


_STATIC_ENV_CACHE: str | None = None


def static_environment() -> str:
    """Stable facts about this computer (cached so the system prompt prefix stays identical across turns)."""
    global _STATIC_ENV_CACHE
    if _STATIC_ENV_CACHE is not None:
        return _STATIC_ENV_CACHE
    lines = [
        f"- OS: {_os_name()}, {platform.machine()}",
        f"- Shell: {_shell()}",
        f"- User: {getpass.getuser()}, home folder: {Path.home()}",
    ]
    if sys.platform.startswith("linux"):
        session = os.environ.get("XDG_SESSION_TYPE") or ("wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11")
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
        lines.append(f"- Desktop: {desktop or 'unknown'} on {session}")
    found = [tool for tool in _PACKAGE_TOOLS if shutil.which(tool)]
    if found:
        lines.append(f"- Installed tools: {', '.join(found)}")
    if sys.platform.startswith("linux"):
        lines.append("- sudo cannot ask for a password here. For admin commands use pkexec (it shows a password dialog)"
                     if shutil.which("pkexec") else "- sudo cannot ask for a password here, so admin commands may fail.")
    _STATIC_ENV_CACHE = "The user's computer:\n" + "\n".join(lines)
    return _STATIC_ENV_CACHE


def current_time_note() -> str:
    """Volatile timestamp kept out of the system prompt so provider prompt caching keeps hitting."""
    return f"Now: {time.strftime('%A %d %B %Y, %H:%M %Z')}"


def environment() -> str:
    """Facts about this computer including the current time (kept for callers expecting the full block)."""
    return f"{static_environment()}\n- {current_time_note()}"
