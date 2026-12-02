"""Error reporting: log to a file, show in the HUD, and keep background loops alive."""
from __future__ import annotations

import logging
import sys
import threading
import time
import traceback
from logging.handlers import RotatingFileHandler
from typing import Callable

from friday.core import events, paths

_logger: logging.Logger | None = None


class UserFacingError(RuntimeError):
    """An error whose message is already written for the user, so it is shown as is."""


def _log() -> logging.Logger:
    global _logger
    if _logger is None:
        _logger = logging.getLogger("friday")
        _logger.setLevel(logging.INFO)
        try:
            paths.logs_dir().mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(paths.logs_dir() / "friday.log", maxBytes=512_000, backupCount=2)
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            _logger.addHandler(handler)
        except OSError:
            pass  # logging must never be the thing that fails
    return _logger


def describe(exc: BaseException) -> str:
    """A short, plain sentence for the user (shown in the HUD and spoken)."""
    if isinstance(exc, UserFacingError):
        return str(exc)
    try:
        import openai
    except ImportError:  # pragma: no cover
        openai = None
    if openai is not None:
        if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
            return "The API key was rejected. Check it in Settings."
        if isinstance(exc, openai.RateLimitError):
            return "The language model is rate limiting me. Try again in a moment."
        if isinstance(exc, openai.NotFoundError):
            return "The language model wasn't found. Check the model name in Settings."
        if isinstance(exc, openai.APITimeoutError):
            return "The language model took too long to answer."
        if isinstance(exc, openai.APIConnectionError):
            return "I can't reach the language model. Check your internet, or that Ollama is running."
        if isinstance(exc, openai.APIStatusError):
            return f"The language model returned an error ({exc.status_code})."
    try:
        import sounddevice

        if isinstance(exc, sounddevice.PortAudioError):
            return "I can't use the audio device. Check your microphone and speakers."
    except ImportError:  # pragma: no cover
        pass
    if isinstance(exc, FileNotFoundError):
        return str(exc)
    return f"Something went wrong ({type(exc).__name__}). Details are in the log."


def log_info(message: str) -> None:
    """A diagnostic line in friday.log (not shown to the user)."""
    try:
        _log().info(message)
    except Exception:
        pass


def report(where: str, exc: BaseException | str, show: bool = True) -> str:
    """Log an error with its traceback, print it, and show it in the HUD. Never raises."""
    try:
        if isinstance(exc, BaseException):
            message = describe(exc)
            detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        else:
            message, detail = str(exc), str(exc)
        _log().error("[%s] %s\n%s", where, message, detail)
        print(f"[error] {where}: {message}", file=sys.stderr, flush=True)
        if show:
            events.bus.publish("error", {"where": where, "message": message})
        return message
    except Exception:  # pragma: no cover
        return "Something went wrong."


def guarded_loop(name: str, fn: Callable[[], None], stop: threading.Event, first_delay: float = 3.0,
                 max_delay: float = 30.0) -> None:
    """Run fn until it returns. If it raises, report, wait (with backoff) and run it again."""
    delay = first_delay
    while not stop.is_set():
        started = time.time()
        try:
            fn()
            return
        except Exception as exc:
            report(name, exc)
            events.bus.publish("state", events.IDLE)
        if time.time() - started > 60:  # it ran for a while, so this is a new failure, not a crash loop
            delay = first_delay
        stop.wait(delay)
        delay = min(delay * 2, max_delay)


def enable_thread_dumps() -> None:
    """`kill -USR1 <pid>` writes every thread's stack to friday.log: the way to see where a hang is."""
    import faulthandler
    import signal

    if not hasattr(signal, "SIGUSR1"):  # Windows
        return
    try:
        paths.logs_dir().mkdir(parents=True, exist_ok=True)
        global _dump_file
        _dump_file = open(paths.logs_dir() / "friday.log", "a")  # kept open: faulthandler writes to the fd
        faulthandler.register(signal.SIGUSR1, file=_dump_file, all_threads=True)
    except (OSError, ValueError, RuntimeError):
        pass


_dump_file = None


def install_hooks() -> None:
    """Route uncaught exceptions (main thread and other threads) through report()."""
    sys.excepthook = lambda t, e, tb: report("app", e)
    def thread_hook(args) -> None:
        if not issubclass(args.exc_type, SystemExit):
            report(args.thread.name if args.thread else "thread", args.exc_value)

    threading.excepthook = thread_hook
