"""Permission layer: classify shell commands, ask the user by voice, keep an audit log."""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

from friday.core import paths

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

# Shell commands run without asking unless they match one of these. Each has the reason Friday gives
# when it asks ("I want to run ... It deletes files. Okay?"). Patterns are checked against the whole
# command, so they also catch risky parts of chains (a && b), pipes and $(...) substitutions.
RISKY: list[tuple[str, str]] = [
    (r"\b(sudo|su|doas|pkexec|runas|gsudo)\b|Start-Process\b.*-Verb\s+RunAs", "It needs administrator rights."),
    (r"\b(rm|rmdir|unlink|shred|srm|wipe|rimraf|trash-put)\b|\bfind\b.*\s-(delete|exec\s+rm)\b|\btruncate\b"
     r"|(?i:\b(del|erase|rd)\s)|(?i:remove-item\b)|\bgit\s+clean\b", "It deletes files."),
    (r"(?<![>&\d])>(?![>&])\s*(?!/dev/null\b)(?!NUL\b)\S|\bsed\s+(-\w*\s+)*-i\b|\bdd\b|(?i:\bset-content\b)",
     "It can overwrite a file."),
    (r"\b(mv|move)\b|(?i:\bmove-item\b)|(?i:\bren(ame)?\s)", "It moves or renames files, which can replace existing ones."),
    (r"\b(chmod|chown|chgrp|chattr|setfacl|icacls|takeown)\b", "It changes file permissions."),
    (r"\b(kill|pkill|killall|xkill|taskkill)\b|(?i:\bstop-process\b)", "It stops running programs."),
    (r"\b(shutdown|reboot|poweroff|halt)\b|\binit\s+[06]\b|\bsystemctl\s+(poweroff|reboot|halt|suspend|hibernate)\b"
     r"|(?i:\b(stop|restart)-computer\b)|\bpmset\s+sleepnow\b", "It shuts down, restarts or suspends the computer."),
    (r"\bsystemctl\s+(stop|disable|mask|kill|restart|daemon-reload|edit)\b|\bservice\s+\S+\s+(stop|restart)\b"
     r"|\blaunchctl\s+(unload|remove|bootout|disable)\b|\bsc(\.exe)?\s+(stop|delete|config)\b", "It changes system services."),
    (r"\b(apt|apt-get|aptitude|dnf|yum|zypper)\b.*\b(remove|purge|autoremove|erase)\b|\bpacman\s+-R"
     r"|\b(pip3?|pipx|uv\s+pip|uv\s+tool|conda|mamba)\s+(uninstall|remove)\b|\bnpm\s+(uninstall|rm|remove)\b"
     r"|\bsnap\s+remove\b|\bflatpak\s+(uninstall|remove)\b|\bbrew\s+(uninstall|remove|rm)\b"
     r"|\b(winget|choco|scoop)\s+uninstall\b|\bcargo\s+uninstall\b", "It uninstalls software."),
    (r"\bgit\s+(reset\s+--hard|push\b|checkout\s+--\s|checkout\s+\.|restore\b|branch\s+-D|stash\s+(drop|clear)"
     r"|rebase\b|filter-branch|filter-repo|reflog\s+expire|gc\s+--prune|update-ref\s+-d)", "It can discard or publish git work."),
    (r"\b(curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b.*\|\s*(sudo\s+)?(sh|bash|zsh|dash|fish|python3?|perl|ruby|node|iex|pwsh|powershell)\b"
     r"|\b(bash|sh|zsh)\s+<\(|\beval\b|(?i:\biex\b)|\bbase64\s+(-d|--decode)\b.*\|"
     r"|\b(python3?|perl|ruby|node)\s+-[ce]\b.*\b(system|exec|spawn|subprocess|popen|unlink|rmtree|remove)\b",
     "It runs code downloaded or hidden inside the command."),
    (r"\bcurl\b.*\s(-X\s*(POST|PUT|DELETE|PATCH)|-d\b|--data|-F\b|--form|-T\b|--upload-file)"
     r"|\b(scp|sftp|ftp|rsync|nc|ncat|netcat|socat|mail|sendmail|mutt)\b|\b(npm|yarn|pnpm)\s+publish\b"
     r"|\btwine\s+upload\b|\bgh\s+(release|pr|issue)\s+create\b", "It sends data to another computer."),
    (r"\b(iptables|ip6tables|nft|ufw|firewall-cmd|netsh|pfctl)\b|\bnmcli\s+\S+\s+(delete|down|modify)\b",
     "It changes the firewall or network settings."),
    (r"\b(passwd|chpasswd|useradd|userdel|usermod|groupadd|groupdel|visudo|dscl)\b|(?i:\bnet\s+(user|localgroup)\b)",
     "It changes user accounts."),
    (r"\b(mount|umount|fdisk|gdisk|parted|wipefs|mkswap|swapoff|cryptsetup|diskutil|diskpart|lvremove|vgremove)\b",
     "It changes disks or partitions."),
    (r"(?i:\breg(\.exe)?\s+(add|delete|import)\b)|(?i:\bbcdedit\b)|(?i:\bset-executionpolicy\b)|(?i:\bvssadmin\b)"
     r"|(?i:\bcipher\s+/w\b)|\bdefaults\s+(write|delete)\b|\bcsrutil\b|\bspctl\b|\bnvram\b", "It changes system settings."),
    (r"\bcrontab\s+(-r|-e|\S+\.\w+)|\bat\s+\d|(?i:\bschtasks\s+/(create|delete)\b)", "It changes scheduled tasks."),
    (r"\bdocker\s+(rm|rmi|kill|stop|system\s+prune|volume\s+(rm|prune)|network\s+rm|image\s+prune|container\s+prune)\b"
     r"|\b(kubectl|helm)\s+(delete|uninstall|drain)\b|\bpodman\s+(rm|rmi|system\s+prune)\b", "It removes containers or their data."),
    (r"(\btee|\bcp|\bln|\binstall|\brsync)\b.*\s(/etc|/boot|/usr|/bin|/sbin|/lib|/lib64|/sys|/opt|/var/lib|/System|/Library)\b"
     r"|(?i:c:\\windows\b)|(?i:c:\\program files)", "It writes to system folders."),
    (r"\.ssh\b|\bid_(rsa|ed25519|ecdsa|dsa)\b|\.gnupg\b|/etc/shadow\b|\.aws/credentials\b|\.netrc\b|\.docker/config\.json\b"
     r"|\bkeyring\b|\.kube/config\b|\.git-credentials\b|\bsecret-tool\b|\bsecurity\s+find-(generic|internet)-password\b",
     "It touches private keys or passwords."),
]
_RISKY = [(re.compile(pattern), reason) for pattern, reason in RISKY]

SHELL_POLICIES = ("risky", "changes", "always")  # ask for: risky commands only | anything not read-only | everything


def risk_reason(command: str) -> str | None:
    """Why a command needs confirmation, or None if it looks harmless."""
    for pattern, reason in _RISKY:
        if pattern.search(command):
            return reason
    return None


def _read_only(command: str) -> bool:
    if _SHELL_META.search(command):
        return False
    for segment in command.split("|"):
        words = segment.split()
        if not words or words[0] not in SAFE_COMMANDS:
            return False
    return True


def classify_command(command: str, policy: str = "risky") -> str:
    """Return 'blocked', 'safe' or 'confirm' for a shell command under the user's policy."""
    if any(re.search(p, command) for p in BLOCKED):
        return "blocked"
    if policy == "always":
        return "confirm"
    if risk_reason(command):  # even read-only commands, e.g. cat ~/.ssh/id_rsa
        return "confirm"
    if policy == "changes" and not _read_only(command):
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
        from friday.core import events

        events.bus.publish("hush", "answered")  # answered: stop asking, but the task (and its reply) carries on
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
        path = paths.audit_log()  # looked up each time: tests (and FRIDAY_DATA_DIR) point it elsewhere
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind,
                                "subject": subject[:500], "outcome": outcome[:200]}) + "\n")
    except OSError:
        pass
