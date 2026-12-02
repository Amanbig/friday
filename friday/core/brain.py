"""The agent loop: user text -> LLM -> (tool calls -> results)* -> final answer."""
from __future__ import annotations

import json
import threading
from typing import Any

from friday.core import events
from friday.core import errors, feedback
from friday.core.config import LLMConfig
from friday.core.memory import Memory, get_memory
from friday.core.prompt import DEFAULT_SYSTEM_PROMPT, environment
from friday.core.skills import META_TOOLS, SkillStore, get_skills, is_failure
from friday.core.tools import ToolRegistry

MAX_HISTORY = 24  # messages kept besides the system prompt
LLM_TIMEOUT_S = 45     # per attempt
LLM_RETRIES = 0        # retries are handled in _ask_model, so rate limits can be waited out properly
RATE_LIMIT_TRIES = 3
RATE_LIMIT_MAX_WAIT_S = 20


class Cancelled(Exception):
    """The user pressed Stop while the model was still answering."""


class Brain:
    def __init__(
        self, config: LLMConfig, registry: ToolRegistry, client: Any = None, memory: Memory | None = None,
        skills: SkillStore | None = None,
    ) -> None:
        if client is None:
            from openai import OpenAI

            client = OpenAI(base_url=config.base_url, api_key=config.api_key, timeout=LLM_TIMEOUT_S,
                            max_retries=LLM_RETRIES)
        self.client = client
        self.config = config
        self.registry = registry
        self.memory = memory if memory is not None else get_memory()
        self.skills = skills if skills is not None else get_skills()
        self._turn_calls: list[dict] = []
        self._turn_tools: list[str] = []
        self._context = ""
        self.history: list[dict] = []
        self._lock = threading.Lock()  # one request at a time
        self._cancel = threading.Event()
        events.bus.subscribe("stop", lambda _=None: self.cancel())

    def cancel(self) -> None:
        """Abort the request in progress (takes effect between steps). No-op when idle."""
        if self._lock.locked():
            self._cancel.set()

    def reconfigure(self, config: LLMConfig) -> None:
        """Switch provider/model/key at runtime (used by Settings)."""
        with self._lock:
            from openai import OpenAI

            self.config = config
            self.client = OpenAI(base_url=config.base_url, api_key=config.api_key, timeout=LLM_TIMEOUT_S,
                                 max_retries=LLM_RETRIES)

    def respond(self, text: str) -> str:
        with self._lock:
            self._cancel.clear()
            start = len(self.history)
            try:
                reward, pure = feedback.classify(text)
                rated = bool(reward) and self.memory.rate_last(reward, text)
                if rated:
                    self.skills.feedback_for_last_run(reward)
                    if pure:
                        events.bus.publish("state", events.IDLE)
                        return "Glad that worked."
                events.bus.publish("state", events.THINKING)
                self.history.append({"role": "user", "content": text})
                self._turn_tools = []
                self._turn_calls = []
                self._context = self._build_context(text)
                reply = self._loop()
                self.memory.log_episode(text, reply, self._turn_tools)
                if self._turn_calls:  # remember it so the user can say "save that as a skill"
                    self.skills.last_calls = list(self._turn_calls)
                return reply
            except Exception as exc:
                del self.history[start:]  # drop a half-finished turn so later requests stay valid
                events.bus.publish("state", events.IDLE)
                return errors.report("brain", exc)
            finally:
                self._trim()

    def _build_context(self, text: str) -> str:
        """Relevant saved facts and lessons from past rated episodes, for the system prompt."""
        parts: list[str] = []
        facts = {t for _, t in self.memory.search_facts(text, k=5)} | {t for _, t in self.memory.recent_facts(3)}
        if facts:
            parts.append("Things you know about the user:\n" + "\n".join(f"- {f}" for f in sorted(facts)))
        lessons = []
        for ep in self.memory.experience_for(text):
            tools = ", ".join(ep["tools"]) or "no tools"
            if ep["reward"] > 0:
                lessons.append(f'- For "{ep["user"]}" you used [{tools}] and the user was happy.')
            else:
                note = f' They said: "{ep["comment"]}"' if ep["comment"] else ""
                lessons.append(f'- For "{ep["user"]}" you used [{tools}] and the user was unhappy.{note}')
        if lessons:
            parts.append("Lessons from similar past requests:\n" + "\n".join(lessons))
        skills = self.skills.relevant(text)
        if skills:
            lines = [
                f'- {s["name"]}({", ".join(s["params"])}): {s["description"]} (worked {s["successes"]} of {s["uses"]} times)'
                for s in skills
            ]
            parts.append("Saved skills that may fit this request. Prefer run_skill over redoing the steps:\n" + "\n".join(lines))
        return "\n\n".join(parts)

    def _loop(self) -> str:
        for _ in range(self.config.max_tool_rounds):
            if self._cancel.is_set():
                return "Stopped."
            kwargs: dict[str, Any] = {
                "model": self.config.model,
                "messages": [
                    {"role": "system", "content": self._system_prompt() + (f"\n\n{self._context}" if self._context else "")},
                    *self.history,
                ],
            }
            if self.registry.names():
                kwargs["tools"] = self.registry.schemas()
            try:
                msg = self._ask_model(kwargs)
            except Cancelled:  # stopped while the model was thinking: its answer is dropped when it arrives
                return "Stopped."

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
                if self._cancel.is_set():
                    self.history.append({"role": "tool", "tool_call_id": tc.id, "content": "Cancelled by user."})
                    continue
                self._turn_tools.append(tc.function.name)
                events.bus.publish("tool", {"name": tc.function.name, "arguments": tc.function.arguments})
                result = self.registry.call(tc.function.name, tc.function.arguments)
                events.bus.publish("tool_result", {"name": tc.function.name, "result": result})
                self._record_call(tc.function.name, tc.function.arguments, result)
                self.history.append({"role": "tool", "tool_call_id": tc.id, "content": result[:4000]})
        return "I hit my step limit before finishing that."

    def _system_prompt(self) -> str:
        prompt = self.config.system_prompt or DEFAULT_SYSTEM_PROMPT
        address = self.config.address_as.strip() or "the user"
        return prompt.replace("{address_as}", address) + "\n\n" + environment()

    def _ask_model(self, kwargs: dict):
        """Call the model. Waits out rate limits (as long as the provider asks, a few times) and retries
        one dropped connection. Stop cancels at once, including while waiting."""
        import openai

        attempt = 0
        while True:
            attempt += 1
            try:
                return self._ask_model_once(kwargs)
            except openai.RateLimitError as exc:
                if attempt >= RATE_LIMIT_TRIES:
                    raise
                wait = self._retry_after(exc, default=2.0 * attempt)
            except (openai.APIConnectionError, openai.InternalServerError):
                if attempt >= 2:
                    raise
                wait = 1.0
            for left in range(int(wait + 0.999), 0, -1):  # countdown in the HUD; Stop works throughout
                events.bus.publish("transcript", f"{self.config.provider} is busy (rate limit). Retrying in {left}s...")
                if self._cancel.wait(1.0):
                    raise Cancelled()

    @staticmethod
    def _retry_after(exc, default: float) -> float:
        try:
            value = float(exc.response.headers.get("retry-after", default))
        except (AttributeError, TypeError, ValueError):
            value = default
        return max(1.0, min(value, RATE_LIMIT_MAX_WAIT_S))

    def _ask_model_once(self, kwargs: dict):
        """Call the model on a worker thread so Stop takes effect at once instead of after the request ends."""
        box: dict = {}
        done = threading.Event()

        def call() -> None:
            try:
                box["msg"] = self.client.chat.completions.create(**kwargs).choices[0].message
            except BaseException as exc:  # re-raised on the caller's thread
                box["error"] = exc
            finally:
                done.set()

        threading.Thread(target=call, daemon=True, name="llm-request").start()
        while not done.wait(0.1):
            if self._cancel.is_set():
                raise Cancelled()
        if "error" in box:
            raise box["error"]
        return box["msg"]

    def _record_call(self, name: str, arguments: str, result: str) -> None:
        """Keep successful, non-meta tool calls so they can be saved as a skill."""
        if name in META_TOOLS or is_failure(result):
            return
        try:
            args = json.loads(arguments) if arguments else {}
        except ValueError:
            return
        if isinstance(args, dict):
            self._turn_calls.append({"tool": name, "args": args})

    def _trim(self) -> None:
        if len(self.history) <= MAX_HISTORY:
            return
        cut = len(self.history) - MAX_HISTORY
        # Never start the history on a tool result or the assistant turn that owns it.
        while cut < len(self.history) and self.history[cut]["role"] != "user":
            cut += 1
        self.history = self.history[cut:]
