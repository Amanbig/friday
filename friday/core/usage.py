"""Lightweight token, prompt-cache, latency and vision usage telemetry."""
from __future__ import annotations

import threading
from dataclasses import dataclass


def _get(obj, key: str, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    val = getattr(obj, key, None)
    if val is None:
        extra = getattr(obj, "model_extra", None)
        if isinstance(extra, dict):
            val = extra.get(key)
    return default if val is None else val


def extract_usage(obj) -> dict[str, int]:
    """Read token counts from an OpenAI-compatible response or final stream chunk."""
    usage = _get(obj, "usage")
    if usage is None:
        return {}
    prompt = int(_get(usage, "prompt_tokens", 0) or 0)
    completion = int(_get(usage, "completion_tokens", 0) or 0)
    total = int(_get(usage, "total_tokens", 0) or (prompt + completion))
    details = _get(usage, "prompt_tokens_details")
    cached = int(_get(details, "cached_tokens", 0) or 0)
    if not cached:
        # DeepSeek reports cache hits at the top level of usage.
        cached = int(_get(usage, "prompt_cache_hit_tokens", 0) or 0)
    if not (prompt or completion or total or cached):
        return {}
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cached_tokens": cached,
        "total_tokens": total,
    }


@dataclass
class _Totals:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0
    tools_sent: int = 0
    tools_available: int = 0
    vision_calls: int = 0
    vision_skipped: int = 0
    a11y_hits: int = 0
    fast_calls: int = 0
    strong_calls: int = 0
    escalations: int = 0


class UsageTracker:
    """Thread-safe session and per-turn usage counters."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.session = _Totals()
        self._turn = _Totals()

    def start_turn(self) -> None:
        with self._lock:
            self._turn = _Totals()

    def record_llm(
        self,
        usage: dict[str, int] | None,
        latency_ms: float,
        tools_sent: int = 0,
        tools_available: int = 0,
        tier: str = "",
    ) -> None:
        usage = usage or {}
        with self._lock:
            for target in (self.session, self._turn):
                target.calls += 1
                target.prompt_tokens += int(usage.get("prompt_tokens", 0))
                target.completion_tokens += int(usage.get("completion_tokens", 0))
                target.cached_tokens += int(usage.get("cached_tokens", 0))
                target.total_tokens += int(usage.get("total_tokens", 0))
                target.latency_ms += float(latency_ms)
                target.tools_sent += int(tools_sent)
                target.tools_available += int(tools_available)
                if tier == "fast":
                    target.fast_calls += 1
                elif tier == "strong":
                    target.strong_calls += 1

    def record_escalation(self) -> None:
        with self._lock:
            for target in (self.session, self._turn):
                target.escalations += 1

    def record_vision(self, skipped: bool = False) -> None:
        with self._lock:
            for target in (self.session, self._turn):
                if skipped:
                    target.vision_skipped += 1
                else:
                    target.vision_calls += 1

    def record_a11y_hit(self) -> None:
        with self._lock:
            for target in (self.session, self._turn):
                target.a11y_hits += 1

    @staticmethod
    def _as_dict(t: _Totals) -> dict:
        cache_rate = round(100.0 * t.cached_tokens / t.prompt_tokens, 1) if t.prompt_tokens else 0.0
        avg_tools = round(t.tools_sent / t.calls, 1) if t.calls else 0.0
        avg_avail = round(t.tools_available / t.calls, 1) if t.calls else 0.0
        return {
            "calls": t.calls,
            "prompt_tokens": t.prompt_tokens,
            "completion_tokens": t.completion_tokens,
            "cached_tokens": t.cached_tokens,
            "total_tokens": t.total_tokens,
            "cache_hit_pct": cache_rate,
            "latency_ms": round(t.latency_ms, 1),
            "avg_tools_sent": avg_tools,
            "avg_tools_available": avg_avail,
            "vision_calls": t.vision_calls,
            "vision_skipped": t.vision_skipped,
            "a11y_hits": t.a11y_hits,
            "fast_calls": t.fast_calls,
            "strong_calls": t.strong_calls,
            "escalations": t.escalations,
        }

    def turn_snapshot(self) -> dict:
        with self._lock:
            return self._as_dict(self._turn)

    def session_snapshot(self) -> dict:
        with self._lock:
            return self._as_dict(self.session)

    def format_line(self, snap: dict | None = None) -> str:
        s = snap if snap is not None else self.turn_snapshot()
        call_txt = f"{s['calls']} call{'s' if s['calls'] != 1 else ''}"
        if s["fast_calls"] or s["strong_calls"]:
            esc = f", {s['escalations']} esc" if s["escalations"] else ""
            call_txt += f" (fast {s['fast_calls']}/strong {s['strong_calls']}{esc})"
        parts = [call_txt]
        if s["total_tokens"]:
            parts.append(
                f"{s['prompt_tokens']}in/{s['completion_tokens']}out"
                + (f" ({s['cache_hit_pct']}% cached)" if s["cached_tokens"] else "")
            )
        if s["avg_tools_available"]:
            parts.append(f"tools {s['avg_tools_sent']:g}/{s['avg_tools_available']:g}")
        if s["vision_calls"] or s["vision_skipped"]:
            parts.append(f"vision {s['vision_calls']} ({s['vision_skipped']} skipped)")
        if s["a11y_hits"]:
            parts.append(f"a11y {s['a11y_hits']}")
        parts.append(f"{s['latency_ms']:.0f}ms")
        return " | ".join(parts)


tracker = UsageTracker()
