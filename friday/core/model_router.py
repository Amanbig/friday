"""Fast/strong model routing for lower token cost and faster simple turns.

Zero-LLM classifier picks `fast` for short, single-intent commands (time, volume,
timers, weather, app launch, quick lookups) and `strong` for complex, multi-step,
coding, debugging, analysis, or resumed requests.

Routing is a clean no-op unless `fast_model` is configured and differs from `model`,
so users with a single local or cloud model are never disrupted.
"""
from __future__ import annotations

import re

ESCALATE_AT_STEP = 3  # if a fast-tier turn still hasn't finished by this step, promote to strong

_STRONG_WORDS = re.compile(
    r"\b(debug|refactor|architect|architecture|analy[sz]e|compare|comparison|research|"
    r"optimi[sz]e|migrate|migration|review|diagnose|troubleshoot|traceback|exception|"
    r"crash|crashed|broken|bug|error|failed|failure|regex|sql|dockerfile|docker|kubernetes|"
    r"rebase|merge conflict|create_tool|new tool|write a (?:script|program|function|tool|test|class)|"
    r"build a|implement|design|automate|step[- ]by[- ]step|multi[- ]step|why (?:is|does|did|won't|isn't))\b",
    re.I,
)

_CHAIN_MARKERS = re.compile(
    r"\b(and then|after that|then also|once that's done|followed by|finally)\b|;",
    re.I,
)


def is_active(fast_model: str, strong_model: str, enabled: bool = True) -> bool:
    """True when fast/strong routing has two distinct models configured."""
    f = (fast_model or "").strip()
    s = (strong_model or "").strip()
    return bool(enabled and f and s and f != s)


def classify_tier(
    text: str,
    *,
    continuing: bool = False,
    skills_matched: bool = False,
) -> tuple[str, str]:
    """Return ('fast' | 'strong', reason) for a user request."""
    if continuing:
        return "strong", "continuing"
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return "fast", "empty"
    if _STRONG_WORDS.search(cleaned):
        return "strong", "complex_keyword"
    if len(cleaned) > 180:
        return "strong", "long_request"
    if len(_CHAIN_MARKERS.findall(cleaned)) >= 1 and len(cleaned) > 60:
        return "strong", "multi_step"
    # Running a proven saved skill is cheap even if the phrasing is a bit longer.
    if skills_matched and len(cleaned) <= 180:
        return "fast", "matched_skill"
    return "fast", "simple_request"


def should_escalate(
    current_tier: str,
    step: int,
    *,
    tool_failed: bool = False,
    repeated_call: bool = False,
) -> tuple[bool, str]:
    """Decide whether to promote an in-flight fast turn to the strong model."""
    if current_tier != "fast":
        return False, ""
    if tool_failed:
        return True, "tool_failed"
    if repeated_call:
        return True, "repeated_call"
    if step >= ESCALATE_AT_STEP:
        return True, "multi_step"
    return False, ""
