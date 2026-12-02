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
            handler = RotatingFileHandler(paths.logs_dir() / "friday.log", maxBytes=512_000, backupCount=2, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            _logger.addHandler(handler)
        except OSError:
            pass  # logging must never be the thing that fails
    return _logger


def provider_message(exc: BaseException) -> str:
    """The reason an API gave for an error. Handles {"error": {"message"}}, {"message"} and Gemini's
    list-wrapped [{"error": {...}}], which the OpenAI SDK doesn't unpack (it only says "Error code: 400")."""
    body = getattr(exc, "body", None)
    if isinstance(body, list) and body:
        body = body[0]
    if isinstance(body, dict):
        inner = body.get("error", body)
        if isinstance(inner, dict) and inner.get("message"):
            return str(inner["message"]).strip()
        if isinstance(body.get("detail"), str):  # Mistral: {"detail": "Invalid API Key"}
            return body["detail"].strip()
        if isinstance(inner, str):
            return inner.strip()
    response = getattr(exc, "response", None)
    try:
        text = response.text if response is not None else ""
    except Exception:
        text = ""
    return " ".join(text.split())[:200]


def describe(exc: BaseException) -> str:
    """A short, plain sentence for the user (shown in the HUD and spoken)."""
    if isinstance(exc, UserFacingError):
        return str(exc)
    try:
        import openai
    except ImportError:  # pragma: no cover
        openai = None
    if openai is not None:
        reason = provider_message(exc) if isinstance(exc, openai.APIStatusError) else ""
        low = reason.lower()
        if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError) or (
                "api key" in low and any(w in low for w in ("valid", "invalid", "pass", "missing", "expired"))):
            return "The API key was rejected. Check it in Settings."  # Gemini says this with a 400
        if any(w in low for w in ("function calling is not enabled", "does not support tools", "tool use is not supported",
                                  "tools are not supported", "does not support function")):
            return "This model can't use tools, and Friday needs them. Pick another model in Settings."
        if isinstance(exc, openai.RateLimitError):
            return "The language model is rate limiting me. Try again in a moment."
        if isinstance(exc, openai.NotFoundError):
            return "The language model wasn't found. Check the model name in Settings."
        if isinstance(exc, openai.APITimeoutError):
            return "The language model took too long to answer."
        if isinstance(exc, openai.APIConnectionError):
            return "I can't reach the language model. Check your internet, or that Ollama or LM Studio is running."
        if isinstance(exc, openai.APIStatusError):
            said = f": {reason[:160]}" if reason and reason != f"Error code: {exc.status_code}" else ""
            return f"The language model returned an error ({exc.status_code}){said}"
    sounddevice = sys.modules.get("sounddevice")  # never import it here: that can fail too (no sound system)
    if sounddevice is not None and isinstance(exc, getattr(sounddevice, "PortAudioError", ())):
        return "I can't use the audio device. Check your microphone and speakers."
    if "PortAudio" in str(exc):
        return f"The audio system isn't working ({str(exc)[:120]}). Typing still works."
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
            response = getattr(exc, "response", None)
            if response is not None:  # keep what the provider actually said (headers carry no secrets)
                try:
                    detail += f"\nresponse body: {response.text[:2000]}"
                except Exception:
                    pass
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
        _dump_file = open(paths.logs_dir() / "friday.log", "a", encoding="utf-8")  # kept open: faulthandler writes to the fd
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
