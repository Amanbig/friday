"""Detect praise or complaints in what the user says about Friday's last action."""
from __future__ import annotations

import re

_POSITIVE = re.compile(
    r"\b(thanks|thank you|good job|well done|nice|perfect|great|awesome|exactly|that'?s right|"
    r"that worked|works|good)\b", re.I)
_NEGATIVE = re.compile(
    r"\b(wrong|not what i|that'?s not|didn'?t work|doesn'?t work|bad|incorrect|no,? i meant|"
    r"i said|not right|mistake|try again|you messed|useless|terrible)\b|^\s*no\b", re.I)

PRAISE_MAX_WORDS = 6  # longer sentences are probably new requests, not pure praise


def classify(text: str) -> tuple[int, bool]:
    """Return (reward, is_pure_feedback). reward is +1, -1 or 0.

    Pure feedback (short praise) needs no further handling. Negative feedback is usually
    a correction ("no, I meant the other file"), so it is NOT pure: it still goes to the brain.
    """
    words = len(text.split())
    if _NEGATIVE.search(text):
        return -1, False
    if _POSITIVE.search(text):
        return 1, words <= PRAISE_MAX_WORDS
    return 0, False
