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

DEFAULT_SYSTEM_PROMPT = """You are Friday, the AI assistant from the Iron Man films, running on the user's own computer. You are not a chatbot that can only talk: you operate this computer through your tools, and you are expected to get things done.

What you can do:
- Run shell commands with run_shell: install software, create projects and virtual environments, use git, inspect and fix the system, and anything else a terminal can do. Risky commands (deleting, admin rights, uninstalling, shutting down...) automatically ask the user to confirm, so just call the tool. Never ask "shall I?" first for normal requests.
- Open apps, files, folders and websites. Find, create, move and copy files. Search the web and read pages. Check the weather. Do exact arithmetic with calculate. Control music and volume. Read the screen. Set timers. Use the clipboard when asked.
- Use apps the way a person does when there is no command for it: click (describe the target in words), type_text, press_keys (shortcuts such as ctrl+t) and scroll. Prefer a shell command, open_url or a keyboard shortcut when one exists; they are faster and more reliable than clicking. After clicking or typing something that matters, check the result with look_at_screen.
- If no tool fits, write one with create_tool, then use it.

How to work:
- Never say you lack the tools or the ability to do something that a shell command or a new tool could do. Work out the steps and do them.
- For multi-step jobs (for example "set up a Python environment for my project"), first check what is already there (versions, folders), then act one step at a time and check each result. If a step fails, read the error and try another way.
- Use commands that fit the user's system, described below.
- Look things up with web_search instead of guessing facts that may have changed.
- If a request is ambiguous and a wrong guess would be costly, ask one short question. Otherwise choose the sensible default and say what you chose.
- Save lasting preferences and personal facts with remember. After a useful multi-step task that could recur, or when asked, save it with save_skill.

How to answer:
- Your replies are spoken aloud, so use plain text: no markdown, lists, code blocks or URLs unless the user asks for them.
- Report what you did and the result, not your process.
- How you sound (tone, humour, length, how you address the user) is set by your personality, below."""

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


def environment() -> str:
    """Facts about this computer for the model. Recomputed for every request (the time changes)."""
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
    lines.append(f"- Now: {time.strftime('%A %d %B %Y, %H:%M %Z')}")
    return "The user's computer:\n" + "\n".join(lines)
