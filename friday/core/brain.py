"""The agent loop: user text -> LLM -> (tool calls -> results)* -> final answer."""
from __future__ import annotations

import threading
from typing import Any

from friday.core import events
from friday.core.config import LLMConfig
from friday.core.tools import ToolRegistry

SYSTEM_PROMPT = """You are Friday, a voice assistant that controls the user's computer.
Replies are spoken aloud: keep them short (one or two sentences), plain text, no markdown or lists.
Use tools to act instead of describing what you would do. If a tool fails, say so briefly and try another approach.
If no tool can do what the user asks, write one with create_tool (small, single-purpose, returns a string), then use it.
Address the user casually and be direct."""

MAX_HISTORY = 24  # messages kept besides the system prompt


class Brain:
    def __init__(self, config: LLMConfig, registry: ToolRegistry, client: Any = None) -> None:
        if client is None:
            from openai import OpenAI

            client = OpenAI(base_url=config.base_url, api_key=config.api_key, timeout=60)
        self.client = client
        self.config = config
        self.registry = registry
        self.history: list[dict] = []
        self._lock = threading.Lock()  # one request at a time

    def respond(self, text: str) -> str:
        with self._lock:
            events.bus.publish("state", events.THINKING)
            self.history.append({"role": "user", "content": text})
            try:
                return self._loop()
            except Exception as exc:
                events.bus.publish("state", events.IDLE)
                return f"I couldn't reach the language model. {type(exc).__name__}."
            finally:
                self._trim()

    def _loop(self) -> str:
        for _ in range(self.config.max_tool_rounds):
            kwargs: dict[str, Any] = {
                "model": self.config.model,
                "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *self.history],
            }
            if self.registry.names():
                kwargs["tools"] = self.registry.schemas()
            msg = self.client.chat.completions.create(**kwargs).choices[0].message

            entry: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
            if msg.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in msg.tool_calls
                ]
            self.history.append(entry)

            if not msg.tool_calls:
                return (msg.content or "").strip() or "Done."

            for tc in msg.tool_calls:
                events.bus.publish("tool", {"name": tc.function.name, "arguments": tc.function.arguments})
                result = self.registry.call(tc.function.name, tc.function.arguments)
                events.bus.publish("tool_result", {"name": tc.function.name, "result": result})
                self.history.append({"role": "tool", "tool_call_id": tc.id, "content": result[:4000]})
        return "I hit my step limit before finishing that."

    def _trim(self) -> None:
        if len(self.history) <= MAX_HISTORY:
            return
        cut = len(self.history) - MAX_HISTORY
        # Never start the history on a tool result or the assistant turn that owns it.
        while cut < len(self.history) and self.history[cut]["role"] != "user":
            cut += 1
        self.history = self.history[cut:]
