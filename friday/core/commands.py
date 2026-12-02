"""Phrases that control Friday itself (as opposed to requests for the LLM)."""
from __future__ import annotations

import re

STOP_RE = re.compile(
    r"^\W*(?:(?:hey|okay|ok)\s+)?(?:friday\W+)?"
    r"(?:stop|cancel|abort|halt|enough|never\s*mind|shut\s*up|be\s+quiet)"
    r"(?:\s+(?:that|it|this|everything|please|now|talking))*\W*$",
    re.IGNORECASE,
)


def is_stop(text: str) -> bool:
    return bool(STOP_RE.match(text))
