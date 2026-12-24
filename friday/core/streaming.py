"""Streaming replies: rebuild the model's message from streamed pieces, and cut its text into sentences that can be
spoken while the rest is still arriving.

What has to survive streaming, because later requests must send it back (see brain.py):
  - tool calls, which arrive as pieces of the name and arguments, per call index
  - Gemini's thought signatures (extra_content on a tool call)
  - DeepSeek's reasoning_content and OpenRouter's reasoning_details
"""
from __future__ import annotations

import json
import re
import threading
from types import SimpleNamespace as NS
from typing import Any, Callable, Iterable

from friday.core import usage as usage_mod

_SENTENCE_END = re.compile(r"(?<=[.!?…])[\"')\]]*\s+")
MIN_SENTENCE = 12  # very short pieces ("Sure.") are joined to the next sentence so speech doesn't sound choppy


class SentenceSplitter:
    """Feed text as it streams in; get back complete sentences."""

    def __init__(self) -> None:
        self._buffer = ""

    def feed(self, text: str) -> list[str]:
        self._buffer += text
        out: list[str] = []
        start = 0
        for match in _SENTENCE_END.finditer(self._buffer):
            sentence = self._buffer[start:match.end()].strip()
            if len(sentence) < MIN_SENTENCE:
                continue  # keep it, join it to the next one
            out.append(sentence)
            start = match.end()
        self._buffer = self._buffer[start:]
        return out

    def flush(self) -> str | None:
        rest, self._buffer = self._buffer.strip(), ""
        return rest or None


def _extra(obj: Any, name: str) -> Any:
    value = getattr(obj, name, None)
    if value is None:
        value = (getattr(obj, "model_extra", None) or {}).get(name)
    return value


def _starts_new_call(call: dict, new_id: str | None, new_name: str | None) -> bool:
    if new_id and call["id"] and new_id != call["id"]:
        return True
    if new_name and call["name"] and new_name != call["name"] and call["arguments"]:
        try:
            json.loads(call["arguments"])
            return True  # the previous call's arguments are complete: this name begins another call
        except ValueError:
            return False
    return False


def collect(stream: Iterable, on_text: Callable[[str], None], cancel: threading.Event) -> NS:
    """Read a streamed chat completion. Calls on_text with each piece of the reply's text, and returns a message
    shaped like a non-streamed one (content, tool_calls, and the provider extras)."""
    content: list[str] = []
    reasoning: list[str] = []
    details: list = []
    calls: list[dict] = []
    open_at: dict[int, int] = {}  # stream index -> the call (in `calls`) still being received at that index
    token_usage: dict[str, int] = {}
    try:
        for chunk in stream:
            if cancel.is_set():
                break
            found_usage = usage_mod.extract_usage(chunk)
            if found_usage:
                token_usage = found_usage
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue  # e.g. a usage-only chunk
            delta = choices[0].delta
            if delta is None:
                continue
            if delta.content:
                content.append(delta.content)
                on_text(delta.content)
            piece = _extra(delta, "reasoning_content")
            if isinstance(piece, str):
                reasoning.append(piece)
            more = _extra(delta, "reasoning_details")
            if isinstance(more, list):
                details.extend(more)
            for position, tc in enumerate(getattr(delta, "tool_calls", None) or []):
                index = tc.index if getattr(tc, "index", None) is not None else position
                fn = getattr(tc, "function", None)
                call = calls[open_at[index]] if index in open_at else None
                if call is None or _starts_new_call(call, tc.id, getattr(fn, "name", None)):
                    # Gemini sends each parallel call whole, all with index 0: a new id (or a new name after
                    # complete arguments) at the same index is the next call, not more of the last one.
                    call = {"id": None, "name": "", "arguments": "", "extra": {}}
                    calls.append(call)
                    open_at[index] = len(calls) - 1
                if tc.id:
                    call["id"] = tc.id
                if fn is not None:
                    if fn.name and fn.name != call["name"]:  # usually sent once; some providers repeat it
                        call["name"] = fn.name if not call["name"] else call["name"] + fn.name
                    if fn.arguments:
                        call["arguments"] += fn.arguments
                extra_content = _extra(tc, "extra_content")
                if extra_content:
                    call["extra"]["extra_content"] = extra_content
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
    tool_calls = [
        NS(id=c["id"] or f"call_{i}", type="function", function=NS(name=c["name"], arguments=c["arguments"]),
           model_extra=c["extra"])
        for i, c in enumerate(calls)
    ] or None
    extras = {}
    if reasoning:
        extras["reasoning_content"] = "".join(reasoning)
    if details:
        extras["reasoning_details"] = details
    return NS(content="".join(content) or None, tool_calls=tool_calls, model_extra=extras, usage=token_usage)
