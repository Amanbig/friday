"""Tools that let the model manage long-term memory."""
from __future__ import annotations

from friday.core.memory import get_memory
from friday.core.tools import tool


@tool
def remember(fact: str) -> str:
    """Save a lasting fact about the user or their preferences, e.g. 'User's name is Aman' or 'Prefers Firefox'. One short sentence."""
    fact_id = get_memory().add_fact(fact)
    return f"Remembered (#{fact_id})."


@tool
def recall(query: str) -> str:
    """Search saved facts about the user."""
    hits = get_memory().search_facts(query, k=8)
    return "\n".join(f"#{i}: {t}" for i, t in hits) or "Nothing saved about that."


@tool
def forget(fact_id: int) -> str:
    """Delete a saved fact by its number."""
    return "Forgotten." if get_memory().delete_fact(int(fact_id)) else "No fact with that number."
