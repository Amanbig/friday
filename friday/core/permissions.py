"""Permission layer: classify shell commands, ask the user by voice, keep an audit log."""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

from friday.core import paths

AUDIT_PATH = paths.audit_log()

# Read-only commands that may run without asking.
SAFE_COMMANDS = {
    "ls", "pwd", "date", "uptime", "df", "free", "whoami", "ps", "echo", "head", "tail",
    "grep", "uname", "hostname", "which", "wc", "du", "nvidia-smi", "lscpu", "cat", "id",
    "ip", "sensors", "lsblk", "env", "printenv", "whereis", "file", "stat", "sort", "uniq",
    # Windows equivalents
    "dir", "type", "where", "ver", "tasklist", "ipconfig", "systeminfo", "findstr",
}
# Never run, even if the user says yes.
BLOCKED = [
    r"\brm\s+(-\w*\s+)*-\w*[rf]\w*\s+(--no-preserve-root\s+)?/(\s|$|\*)",
    r"\bmkfs(\.\w+)?\b",
    r"\bdd\b.*\bof=/dev/(sd|nvme|mmcblk|hd)",
    r":\(\)\s*\{.*\};\s*:",
    r">\s*/dev/(sd|nvme|mmcblk|hd)",
    r"\bchmod\s+-R\s+\S*\s*/(\s|$)",
    r"(?i)\bformat\s+[a-z]:",
    r"(?i)\b(del|erase)\b.*\s/s\b.*\s[a-z]:\\?(\s|$)",
    r"(?i)\b(rd|rmdir)\b.*\s/s\b.*\s[a-z]:\\?(\s|$)",
    r"(?i)remove-item\b.*-recurse.*\s[a-z]:\\?(\s|$)",
]
_SHELL_META = re.compile(r"[;&`<>]|\$\(|\|\||\n")


def classify_command(command: str) -> str:
    """Return 'blocked', 'safe' or 'confirm'."""
    if any(re.search(p, command) for p in BLOCKED):
        return "blocked"
    if _SHELL_META.search(command):
        return "confirm"
    for segment in command.split("|"):
        words = segment.split()
        if not words or words[0] not in SAFE_COMMANDS:
            return "confirm"
        if words[0] in {"cat", "head", "tail", "grep"} and any(
            any(mark in w.lower() for mark in (".ssh", "/etc/shadow", ".gnupg", "id_rsa", "id_ed25519")) for w in words
        ):
            return "confirm"
    return "safe"


class Confirmation:
    """Asks a yes/no question out loud and waits for the next utterance."""

    YES = re.compile(r"\b(yes|yeah|yep|yup|sure|confirm|do it|go ahead|proceed|affirmative|okay|ok)\b", re.I)
    NO = re.compile(r"\b(no|nope|nah|cancel|stop|don't|do not|negative|abort)\b", re.I)

    def __init__(self) -> None:
        self._speak: Callable[[str], None] = lambda text: print(f"[confirm] {text}")
        self._answer: bool | None = None
        self._event = threading.Event()
        self.pending = False
        self._lock = threading.Lock()

    def set_speaker(self, speak: Callable[[str], None]) -> None:
        self._speak = speak

    def ask(self, question: str, timeout: float = 20.0) -> bool:
        """Block until the user answers. Silence or unclear answers count as no."""
        with self._lock:  # one question at a time
            self._answer = None
            self._event.clear()
            self.pending = True
            self._speak(f"{question} Say yes or no.")
            # Wait for TTS to finish before the timeout starts, so long questions aren't cut off.
            from friday.core import events

            # ...but never wait forever: if the speaker is stalled, start listening anyway after 30 s.
            time.sleep(0.3)
            deadline = time.monotonic() + 30
            while events.speaking.is_set() and time.monotonic() < deadline and not self._event.is_set():
                time.sleep(0.1)
            self._event.wait(timeout)
            self.pending = False
            return self._answer is True

    def cancel(self, _payload=None) -> None:
        """Deny any pending question immediately."""
        if self.pending:
            self._answer = False
            self._event.set()

    def offer(self, text: str) -> bool:
        """Feed an utterance. Returns True if it was consumed as an answer."""
        if not self.pending:
            return False
        if self.NO.search(text):
            self._answer = False
        elif self.YES.search(text):
            self._answer = True
        else:
            return True  # unclear: swallow it and keep waiting
        self._event.set()
        return True


confirmation = Confirmation()


def _wire_stop() -> None:
    from friday.core import events

    events.bus.subscribe("stop", confirmation.cancel)


_wire_stop()


def authorize(action: str, level: str = "confirm") -> bool:
    """Gate an action. level: 'safe' runs, 'confirm' asks, 'blocked' refuses."""
    if level == "safe":
        audit("authorize", action, "auto-allowed")
        return True
    if level == "blocked":
        audit("authorize", action, "blocked")
        return False
    allowed = confirmation.ask(f"I want to {action.rstrip('.')}. Okay?")
    audit("authorize", action, "user-approved" if allowed else "user-denied")
    return allowed


def audit(kind: str, subject: str, outcome: str) -> None:
    try:
        AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(AUDIT_PATH, "a") as f:
            f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind,
                                "subject": subject[:500], "outcome": outcome[:200]}) + "\n")
    except OSError:
        pass
