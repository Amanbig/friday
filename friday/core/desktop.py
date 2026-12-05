"""Which window the user is working in, so "close this" or "summarise this page" has a meaning.

A background tracker notes the focused window every second or so and remembers the last one that isn't
Friday's own HUD (typing a command focuses the HUD, but "this" means the window before it). Its app name and
title are added to each request. Titles can be private (an e-mail subject, a document name), so this can be
turned off with [context] active_window = false, and password managers never have their title sent.

Linux: X11 only (Wayland gives apps no way to ask). Windows: the foreground window. macOS: the frontmost app's
name only, since window titles need the Accessibility permission.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

POLL_S = 1.0
STALE_S = 15 * 60  # a window noted longer ago than this is not "the one I'm in" any more
MAX_TITLE = 120
# Their titles name the entry that's open; only the app name is sent.
PRIVATE_APPS = ("keepass", "1password", "bitwarden", "lastpass", "enpass", "seahorse", "kwalletmanager",
                "dashlane", "proton pass", "nordpass")
DEFAULTS = {"active_window": True}


def settings(data: dict | None = None) -> dict:
    from friday.core import config

    data = data if data is not None else config.read_config()
    return {**DEFAULTS, **dict(data.get("context", {}))}


# ---- reading the focused window, per OS ---------------------------------------------------------------
def _process_name(pid: int | None) -> str:
    if not pid:
        return ""
    try:
        import psutil

        return psutil.Process(pid).name()
    except Exception:
        return ""


_x = None  # (display, atoms) kept open: opening the X connection each second would be wasteful


def _x11() -> dict | None:
    global _x
    if os.environ.get("XDG_SESSION_TYPE") == "wayland" or not os.environ.get("DISPLAY"):
        return None
    from Xlib import X, display

    if _x is None:
        d = display.Display()
        _x = (d, {name: d.intern_atom(name) for name in
                  ("_NET_ACTIVE_WINDOW", "_NET_WM_NAME", "_NET_WM_PID", "UTF8_STRING")})
    d, atoms = _x
    try:
        active = d.screen().root.get_full_property(atoms["_NET_ACTIVE_WINDOW"], X.AnyPropertyType)
        if not active or not active.value or not active.value[0]:
            return None
        window = d.create_resource_object("window", active.value[0])
        name = window.get_full_property(atoms["_NET_WM_NAME"], atoms["UTF8_STRING"])
        title = name.value.decode("utf-8", "replace") if name and isinstance(name.value, bytes) else ""
        if not title:
            legacy = window.get_wm_name()
            title = legacy if isinstance(legacy, str) else ""
        pid_prop = window.get_full_property(atoms["_NET_WM_PID"], X.AnyPropertyType)
        pid = int(pid_prop.value[0]) if pid_prop and len(pid_prop.value) else None
        wm_class = window.get_wm_class() or ("", "")
        app = _process_name(pid) or (wm_class[1] if len(wm_class) > 1 else "") or (wm_class[0] if wm_class else "")
        return {"app": app, "title": title, "pid": pid, "id": int(active.value[0])}
    except Exception:
        _x = None  # the window went away mid-read, or the connection broke: start again next time
        return None


def _windows() -> dict | None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return {"app": _process_name(pid.value).removesuffix(".exe"), "title": buffer.value, "pid": pid.value or None,
            "id": int(hwnd)}


def _macos() -> dict | None:
    def ask(*args: str) -> str:
        return subprocess.run(["lsappinfo", *args], capture_output=True, text=True, timeout=2).stdout

    front = ask("front").strip()
    if not front:
        return None
    info = ask("info", "-only", "name", "-only", "pid", front)
    app, pid = "", None
    for line in info.splitlines():
        key, _, value = line.partition("=")
        value = value.strip().strip('"')
        if "DisplayName" in key or key.strip('" ') == "LSDisplayName":
            app = value
        elif "pid" in key.lower() and value.isdigit():
            pid = int(value)
    return {"app": app, "title": "", "pid": pid} if app else None


def focused_window() -> dict | None:
    """{"app", "title", "pid"} of the window that has the focus now, or None if it can't be told."""
    try:
        if sys.platform == "win32":
            return _windows()
        if sys.platform == "darwin":
            return _macos()
        return _x11()
    except Exception:
        return None


def focus(window: dict) -> bool:
    """Bring a window noted by focused_window() to the front. Best effort: returns whether it was tried."""
    try:
        if sys.platform == "win32":
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = window.get("id")
            if not hwnd:
                return False
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE, in case it's minimised
            return bool(user32.SetForegroundWindow(hwnd))
        if sys.platform == "darwin":
            if not window.get("app"):
                return False
            subprocess.run(["open", "-a", window["app"]], capture_output=True, timeout=5)
            return True
        if _x is None or not window.get("id"):
            return False
        from Xlib import X
        from Xlib.protocol import event

        d, _ = _x
        root = d.screen().root
        target = d.create_resource_object("window", window["id"])
        message = event.ClientMessage(window=target, client_type=d.intern_atom("_NET_ACTIVE_WINDOW"),
                                      data=(32, [2, X.CurrentTime, 0, 0, 0]))  # 2 = asked for by the user
        root.send_event(message, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        d.flush()
        return True
    except Exception:
        return False


def refocus_user_window(settle_s: float = 0.3) -> None:
    """If Friday's own window has the focus (the user just typed a command into it), give the focus back to the
    window they were working in, so typed text and key presses land there."""
    now = focused_window()
    if now and now.get("pid") != os.getpid():
        return
    window = tracker.current()
    if window and focus(window):
        time.sleep(settle_s)


# ---- remembering the user's window ----------------------------------------------------------------------
class Tracker:
    """Remembers the last focused window that isn't Friday's own."""

    def __init__(self, read=focused_window, own_pid: int | None = None) -> None:
        self._read = read
        self._own_pid = own_pid if own_pid is not None else os.getpid()
        self.last: dict | None = None
        self.seen_at = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def poll(self) -> None:
        window = self._read()
        if window and window.get("pid") != self._own_pid and (window.get("app") or window.get("title")):
            self.last, self.seen_at = window, time.monotonic()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="active-window")
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self.poll()
            self._stop.wait(POLL_S)

    def current(self) -> dict | None:
        if self.last and time.monotonic() - self.seen_at < STALE_S:
            return self.last
        return None


tracker = Tracker()


def describe(window: dict | None) -> str:
    """The line added to a request, e.g. 'The user's active window: Firefox, titled "Kubernetes docs".'"""
    if not window:
        return ""
    app = str(window.get("app") or "").strip()
    title = " ".join(str(window.get("title") or "").split())
    if any(name in app.lower() or name in title.lower() for name in PRIVATE_APPS):
        title = ""  # never send what's open in a password manager
    if len(title) > MAX_TITLE:
        title = title[:MAX_TITLE - 3] + "..."
    if not app and not title:
        return ""
    what = app or "an app"
    titled = f', titled "{title}"' if title and title != app else ""
    return (f"The user's active window (what \"this\" usually means): {what}{titled}. To act on it, use its app "
            f"name with tools such as close_app.")


def context_note() -> str:
    """For the request's context: the user's window, unless turned off."""
    try:
        if not settings()["active_window"]:
            return ""
    except Exception:
        pass
    return describe(tracker.current())
