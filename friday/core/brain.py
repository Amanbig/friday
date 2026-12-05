"""The agent loop: user text -> LLM -> (tool calls -> results)* -> final answer."""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable

from friday.core import events
from friday.core import errors, feedback, streaming
from friday.core.config import LLMConfig
from friday.core.memory import Memory, get_memory
from friday.core.prompt import DEFAULT_SYSTEM_PROMPT, environment
from friday.core.skills import META_TOOLS, SkillStore, get_skills, is_failure
from friday.core.tools import ToolRegistry

MAX_HISTORY = 24  # messages kept besides the system prompt
MAX_TASK_MESSAGES = 160  # a task that's being continued keeps its earlier steps, up to this many messages
LOW_BUDGET = 2           # with this many steps left, Friday is told to wrap up
LLM_TIMEOUT_S = 45     # per attempt
LLM_RETRIES = 0        # retries are handled in _ask_model, so rate limits can be waited out properly
# Free plans often limit requests per MINUTE and don't say how long to wait, so waits grow to cover a minute.
RATE_LIMIT_WAITS = (5.0, 15.0, 30.0)  # seconds before the 2nd, 3rd and 4th try, when the provider gives no hint
RATE_LIMIT_MAX_WAIT_S = 60
MAX_GAP_S = 30.0                      # after a rate limit, requests are spaced out by up to this much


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
        self._stream_ok = True    # turned off for the session if the provider refuses streamed replies
        self._on_sentence: Callable[[str], None] | None = None
        self._spoken_now = False  # whether the current model message has been spoken while it streamed
        self.final_spoken = False  # whether the last reply was already spoken while it streamed
        self._gap = 0.0           # seconds between requests; grows after a rate limit, shrinks after successes
        self._last_request = 0.0
        self._task_start: dict | None = None  # the user message that began the task in progress (kept by _trim)
        self.resumable = False    # the last request ran out of steps; "continue" picks it up with a new budget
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

    def respond(self, text: str, on_sentence: Callable[[str], None] | None = None) -> str:
        """Answer one request. With on_sentence, the reply is streamed and each sentence is handed over as soon as
        it is complete, so it can be spoken while the rest is still being written; final_spoken then says whether
        the reply was already delivered that way."""
        with self._lock:
            self._on_sentence = on_sentence
            self.final_spoken = False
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
                message = {"role": "user", "content": text}
                self.history.append(message)
                if not self.resumable:  # a new task; after running out of steps, the old one may be continued
                    self._task_start = message
                self.resumable = False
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
        from friday.core import desktop

        window = desktop.context_note()
        if window:
            parts.append(window)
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
        budget = max(1, self.config.max_tool_rounds)
        for step in range(1, budget + 1):
            if self._cancel.is_set():
                return "Stopped."
            system = self._system_prompt() + (f"\n\n{self._context}" if self._context else "")
            kwargs: dict[str, Any] = {
                "model": self.config.model,
                "messages": [{"role": "system", "content": f"{system}\n\n{budget_note(step, budget)}"}, *self.history],
            }
            if self.registry.names():
                kwargs["tools"] = self.registry.schemas()
            try:
                msg = self._ask_model(kwargs)
            except Cancelled:  # stopped while the model was thinking: its answer is dropped when it arrives
                return "Stopped."

            # With tool calls the content may be empty; send null then (strict APIs such as Gemini reject "").
            entry: dict[str, Any] = {"role": "assistant", "content": msg.content or (None if msg.tool_calls else "")}
            if msg.tool_calls:
                entry["tool_calls"] = [_replay_tool_call(tc) for tc in msg.tool_calls]
            # Reasoning the provider returned must go back with later requests when tools are used:
            # DeepSeek's thinking mode refuses the request (400) otherwise, for every earlier assistant turn,
            # and OpenRouter carries Gemini's reasoning state in reasoning_details. Only echoed when returned.
            for field in ("reasoning_content", "reasoning_details"):
                value = _extra(msg, field)
                if value:
                    entry[field] = value
            self.history.append(entry)

            if not msg.tool_calls:
                self.final_spoken = self._spoken_now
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
        return self._out_of_steps(budget)

    def _out_of_steps(self, budget: int) -> str:
        """All steps used and the task isn't finished: say what's done and what's left, and offer to continue.
        The work so far stays in the history, so "continue" carries on from here with a fresh budget."""
        done = [c["tool"] for c in self._turn_calls]
        ask = (f"You have used all {budget} steps for this request. Do not call any tools. If the tool results "
               "above already complete the request, just give the answer. Otherwise, in two or three short "
               "sentences, say what you have done and what is still left, and end by asking if you should continue.")
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": [{"role": "system", "content": self._system_prompt()}, *self.history,
                         {"role": "user", "content": ask}],
        }
        if self.registry.names():  # some providers refuse a history with tool calls unless tools are declared
            kwargs["tools"] = self.registry.schemas()
            kwargs["tool_choice"] = "none"
        summary = ""
        try:
            msg = self._ask_model(kwargs)
            if not msg.tool_calls:
                summary = (msg.content or "").strip()
                self.final_spoken = self._spoken_now
        except Cancelled:
            return "Stopped."
        except Exception as exc:  # the summary is a courtesy; never lose the reply over it
            errors.log_info(f"summary after running out of steps failed: {exc}")
        if not summary:
            self.final_spoken = False
            steps = f" I got through {len(done)} steps ({', '.join(dict.fromkeys(done))})." if done else ""
            summary = f"I ran out of steps before finishing that.{steps} Shall I continue?"
        self.resumable = summary.rstrip().endswith("?")  # an answer, not an offer to go on: nothing to resume
        self.history.append({"role": "assistant", "content": summary})
        return summary

    def _system_prompt(self) -> str:
        prompt = self.config.system_prompt or DEFAULT_SYSTEM_PROMPT
        address = self.config.address_as.strip() or "the user"
        parts = [prompt.replace("{address_as}", address), self.config.personality, environment()]
        return "\n\n".join(p for p in parts if p)

    def _ask_model(self, kwargs: dict):
        """Call the model. Rate limits are waited out (as long as the provider asks, or growing waits that cover
        a per-minute limit) and later requests are spaced out so a multi-step task stops tripping the limit.
        One dropped connection is retried. Stop cancels at once, including while waiting."""
        import openai

        attempt = 0
        while True:
            attempt += 1
            self._pace()
            self._last_request = time.monotonic()
            try:
                msg = self._ask_model_once(kwargs)
                self._gap = self._gap * 0.7 if self._gap > 0.5 else 0.0  # ease off again after successes
                return msg
            except openai.RateLimitError as exc:
                headers = _rate_headers(exc)
                errors.log_info(f"rate limited by {self.config.provider}/{self.config.model} "
                                f"(try {attempt}); headers: {headers or 'none'}")
                if any(k.startswith("x-ratelimit-limit") and v.strip() == "0" for k, v in headers.items()):
                    raise errors.UserFacingError(
                        f"{self.config.provider} allows no requests for {self.config.model} on your plan. "
                        "Pick another model in Settings > General.") from exc
                if attempt > len(RATE_LIMIT_WAITS):
                    raise errors.UserFacingError(
                        f"{self.config.provider} kept refusing requests for {self.config.model} (rate limit). Free plans "
                        "allow only a few requests a minute, and some models none. Wait a minute, or pick another "
                        "model in Settings.") from exc
                wait = _hinted_wait(headers) or RATE_LIMIT_WAITS[attempt - 1]
                self._gap = min(max(self._gap * 2, 3.0), MAX_GAP_S)
            except (openai.APIConnectionError, openai.InternalServerError):
                if attempt >= 2:
                    raise
                wait = 1.0
            except openai.BadRequestError as exc:
                self._save_bad_request(kwargs, exc)
                raise
            self._countdown(wait, f"{self.config.provider} is busy (rate limit). Retrying in {{left}}s...")

    def _save_bad_request(self, kwargs: dict, exc) -> None:
        """Keep the request a provider rejected (400) in logs/last-bad-request.json, so the reason can be found.
        It stays on this computer and is overwritten each time. No API key is in it."""
        try:
            from friday.core import paths

            request = {k: v for k, v in kwargs.items() if k != "tools"}
            request["tools"] = [t.get("function", {}).get("name") for t in kwargs.get("tools", [])]
            request["streamed"] = self._on_sentence is not None and self._stream_ok and self.config.stream
            request["provider"], request["error"] = self.config.provider, errors.provider_message(exc) or str(exc)
            path = paths.logs_dir() / "last-bad-request.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(request, indent=1, default=str, ensure_ascii=False), encoding="utf-8",
                            errors="backslashreplace")
            errors.log_info(f"the rejected request is in {path}")
        except Exception:
            pass

    def _pace(self) -> None:
        """After a rate limit, keep requests at least `_gap` seconds apart."""
        wait = self._last_request + self._gap - time.monotonic()
        if wait > 0.05:
            self._countdown(wait, "Pacing requests to stay under the rate limit... {left}s")

    def _countdown(self, seconds: float, message: str) -> None:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:  # shown in the HUD; Stop works throughout
            if left >= 1.5:
                events.bus.publish("transcript", message.format(left=int(left + 0.999)))
            if self._cancel.wait(min(1.0, left)):
                raise Cancelled()

    def _ask_model_once(self, kwargs: dict):
        """Call the model on a worker thread so Stop takes effect at once instead of after the request ends."""
        box: dict = {}
        done = threading.Event()
        self._spoken_now = False
        stream = self._on_sentence is not None and self._stream_ok and self.config.stream

        def call() -> None:
            try:
                box["msg"] = self._streamed(kwargs) if stream else self.client.chat.completions.create(**kwargs).choices[0].message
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

    def _streamed(self, kwargs: dict):
        """Ask for a streamed reply and hand each finished sentence to the listener as it arrives."""
        import openai

        try:
            response = self.client.chat.completions.create(**kwargs, stream=True)
        except openai.BadRequestError as exc:
            if "stream" not in errors.provider_message(exc).lower():
                raise
            self._stream_ok = False  # this provider or model won't stream: ask normally from now on
            errors.log_info(f"{self.config.provider}/{self.config.model} refused streaming; using normal replies")
            return self.client.chat.completions.create(**kwargs).choices[0].message
        if hasattr(response, "choices"):  # a client that ignored stream=True and answered in one piece
            return response.choices[0].message
        splitter = streaming.SentenceSplitter()

        def on_text(piece: str) -> None:
            for sentence in splitter.feed(piece):
                self._say(sentence)

        message = streaming.collect(response, on_text, self._cancel)
        rest = splitter.flush()
        if rest and not self._cancel.is_set():
            self._say(rest)
        return message

    def _say(self, sentence: str) -> None:
        if self._on_sentence is None or self._cancel.is_set():
            return
        self._spoken_now = True
        try:
            self._on_sentence(sentence)
        except Exception as exc:  # speaking must never break the reply itself
            errors.report("speech output", exc, show=False)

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
        # Keep the task in progress whole (it may be continued), unless it has grown far too long.
        keep = next((i for i, m in enumerate(self.history) if m is self._task_start), None)
        if keep is not None and len(self.history) - keep <= MAX_TASK_MESSAGES:
            cut = min(cut, keep)
        # Never start the history on a tool result or the assistant turn that owns it.
        while cut < len(self.history) and self.history[cut]["role"] != "user":
            cut += 1
        self.history = self.history[cut:]


def budget_note(step: int, budget: int) -> str:
    """Told to the model on every step, so it can plan its work to fit."""
    left = budget - step  # steps after this one
    note = (f"Step budget: this is step {step} of {budget} for this request ({left} more after this). Each reply "
            "with tool calls uses one step, however many tools it calls, so call independent tools together in "
            "one step. Don't spend a step re-checking something a tool already confirmed.")
    if left == 0:
        note += (" This is your last step: if the task can't be finished in it, don't call tools; say what you "
                 "have done, what is left, and ask if you should continue.")
    elif left <= LOW_BUDGET:
        note += " You are nearly out of steps: finish now, or make sure the next steps leave things in a clean state."
    return note


def _rate_headers(exc) -> dict[str, str]:
    """The rate-limit related response headers (no secrets in these), lower-cased."""
    try:
        items = exc.response.headers.items()
    except AttributeError:
        return {}
    return {k.lower(): v for k, v in items if "ratelimit" in k.lower() or k.lower() == "retry-after"}


def _hinted_wait(headers: dict[str, str]) -> float | None:
    """Seconds to wait if the provider said: Retry-After, or a reset time in the x-ratelimit-* headers."""
    for key in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset", "ratelimit-reset"):
        value = headers.get(key, "").strip().lower()
        if not value:
            continue
        try:
            seconds = float(value.rstrip("s")) if not value.endswith("ms") else float(value[:-2]) / 1000
        except ValueError:
            continue
        if seconds > 1e9:  # a Unix timestamp
            seconds -= time.time()
        if seconds > 0:
            return max(1.0, min(seconds, RATE_LIMIT_MAX_WAIT_S))
    return None


def _extra(obj, name: str):
    """A field the OpenAI SDK doesn't define but kept from the reply (provider extensions)."""
    value = getattr(obj, name, None)
    if value is None:
        extra = getattr(obj, "model_extra", None) or {}
        value = extra.get(name)
    return value


def _replay_tool_call(tc) -> dict:
    """A tool call as it must be sent back in the next request.

    Gemini's thinking models attach a thought signature (extra_content.google.thought_signature) that has to be
    echoed exactly, or the next request fails with 400 "Function call is missing a thought_signature".
    """
    call = {
        "id": tc.id,
        "type": "function",
        # A call without arguments may come back as "", which isn't valid JSON for the next request.
        "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
    }
    extra_content = _extra(tc, "extra_content")
    if extra_content:
        call["extra_content"] = extra_content
    return call
