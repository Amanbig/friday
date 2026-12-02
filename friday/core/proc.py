"""Run a subprocess without ever hanging Friday.

`subprocess.run(capture_output=True)` waits until every process holding the output pipe exits. A command
that leaves something running in the background ("firefox &", "nohup ...") then blocks until that program
quits, and a timeout can't help because the background child still holds the pipe. Here output goes to a
temporary file instead, only the command itself is waited for, and a timeout kills its whole process group.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


def run(cmd: str | list[str], *, shell: bool = False, timeout: float = 30, cwd: str | Path | None = None,
        input_text: str | None = None, cancel: threading.Event | None = None) -> tuple[int | None, str]:
    """Returns (exit code, combined stdout+stderr). Exit code is None if the command timed out or `cancel` was set."""
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
    with tempfile.TemporaryFile() as out:
        stdin = subprocess.PIPE if input_text is not None else subprocess.DEVNULL  # never wait on the terminal
        proc = subprocess.Popen(cmd, shell=shell, cwd=cwd, stdin=stdin, stdout=out, stderr=subprocess.STDOUT, **group)
        try:
            if input_text is not None:
                try:
                    proc.stdin.write(input_text.encode())
                    proc.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
            deadline = time.monotonic() + timeout
            while True:  # wait in short steps so Stop can end a long command
                try:
                    code = proc.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if (cancel is not None and cancel.is_set()) or time.monotonic() > deadline:
                        raise
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            code = None
        out.seek(0)
        return code, out.read().decode(errors="replace")


def kill_tree(proc: subprocess.Popen) -> None:
    """Kill a process and everything it started."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=10)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError, subprocess.TimeoutExpired):
        proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
