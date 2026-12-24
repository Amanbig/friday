"""Skill library: named, parameterised sequences of tool calls that worked before.

A skill is stored as data (tool name + arguments per step), never as code. Running one goes
through the normal tool registry, so permission checks apply to every step.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from friday.core.memory import Memory, get_memory

NAME_RE = re.compile(r"[a-z][a-z0-9_]{2,40}")
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_WORD = re.compile(r"[a-z0-9]{3,}")
UNRELIABLE_SCORE = -2  # skills at or below this are no longer suggested
FAILURE_PREFIXES = ("Error", "Refused", "The user declined", "Could not", "Invalid", "Rejected", "Cancelled")

# Tools that never become part of a skill (they manage skills/memory or would recurse).
META_TOOLS = {"run_skill", "save_skill", "list_skills", "delete_skill", "remember", "recall", "forget",
              "list_tools", "load_tools", "create_tool", "remove_tool"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS skills (
  name TEXT PRIMARY KEY, description TEXT, params TEXT, steps TEXT,
  uses INTEGER DEFAULT 0, successes INTEGER DEFAULT 0, score INTEGER DEFAULT 0, ts REAL);
"""


def is_failure(result: str) -> bool:
    return result.lstrip().startswith(FAILURE_PREFIXES)


def parametrize(steps: list[dict], params: dict[str, str]) -> str | None:
    """Replace example values in step arguments with {placeholders}. Returns an error or None."""
    for placeholder, example in params.items():
        if not re.fullmatch(r"[a-z]\w{0,40}", placeholder):
            return f"Invalid parameter name '{placeholder}'."
        example = str(example)
        found = False
        for step in steps:
            for key, value in step["args"].items():
                if isinstance(value, str) and example and example in value:
                    step["args"][key] = value.replace(example, "{" + placeholder + "}")
                    found = True
        if not found:
            return f"The example value '{example}' for '{placeholder}' does not appear in any step."
    return None


def fill(steps: list[dict], args: dict[str, Any], required: list[str]) -> tuple[list[dict] | None, str]:
    """Substitute run-time arguments into steps. Returns (steps, error)."""
    missing = [p for p in required if p not in args]
    if missing:
        return None, f"Missing parameter(s): {', '.join(missing)}."
    out = []
    for step in steps:
        new_args = {}
        for key, value in step["args"].items():
            if isinstance(value, str):
                value = _PLACEHOLDER.sub(lambda m: str(args.get(m.group(1), m.group(0))), value)
            new_args[key] = value
        out.append({"tool": step["tool"], "args": new_args})
    return out, ""


class SkillStore:
    def __init__(self, memory: Memory | None = None) -> None:
        self._mem = memory if memory is not None else get_memory()
        with self._mem._lock, self._mem._db:
            self._mem._db.executescript(SCHEMA)
        self.last_calls: list[dict] = []  # successful calls from the most recent tool-using turn
        self._last_run: tuple[str, float] | None = None

    # ---- storage ---------------------------------------------------------
    def save(self, name: str, description: str, params: dict[str, str], steps: list[dict]) -> None:
        with self._mem._lock, self._mem._db:
            self._mem._db.execute(
                "INSERT INTO skills(name, description, params, steps, ts) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET description=excluded.description, params=excluded.params, "
                "steps=excluded.steps, ts=excluded.ts, uses=0, successes=0, score=0",
                (name, description, json.dumps(list(params)), json.dumps(steps), time.time()))

    def get(self, name: str) -> dict | None:
        with self._mem._lock:
            row = self._mem._db.execute(
                "SELECT name, description, params, steps, uses, successes, score FROM skills WHERE name = ?",
                (name,)).fetchone()
        return self._row(row) if row else None

    def all(self) -> list[dict]:
        with self._mem._lock:
            rows = self._mem._db.execute(
                "SELECT name, description, params, steps, uses, successes, score FROM skills ORDER BY name").fetchall()
        return [self._row(r) for r in rows]

    def delete(self, name: str) -> bool:
        with self._mem._lock, self._mem._db:
            return self._mem._db.execute("DELETE FROM skills WHERE name = ?", (name,)).rowcount > 0

    @staticmethod
    def _row(r: tuple) -> dict:
        return {"name": r[0], "description": r[1], "params": json.loads(r[2]), "steps": json.loads(r[3]),
                "uses": r[4], "successes": r[5], "score": r[6]}

    # ---- selection and learning -----------------------------------------
    def relevant(self, text: str, k: int = 3) -> list[dict]:
        words = set(_WORD.findall(text.lower()))
        scored = []
        for skill in self.all():
            if skill["score"] <= UNRELIABLE_SCORE:
                continue
            haystack = set(_WORD.findall(f'{skill["name"].replace("_", " ")} {skill["description"]}'.lower()))
            overlap = len(words & haystack)
            if overlap:
                scored.append((overlap + 0.1 * skill["score"], skill))
        return [s for _, s in sorted(scored, key=lambda x: -x[0])[:k]]

    def record_run(self, name: str, ok: bool) -> None:
        self._last_run = (name, time.time())
        with self._mem._lock, self._mem._db:
            self._mem._db.execute(
                "UPDATE skills SET uses = uses + 1, successes = successes + ? WHERE name = ?", (1 if ok else 0, name))

    def feedback_for_last_run(self, reward: int, max_age_s: float = 300) -> str | None:
        """Apply the user's reaction to the skill that ran most recently. Returns its name."""
        if not self._last_run or time.time() - self._last_run[1] > max_age_s:
            return None
        name = self._last_run[0]
        with self._mem._lock, self._mem._db:
            self._mem._db.execute("UPDATE skills SET score = score + ? WHERE name = ?", (reward, name))
        self._last_run = None
        return name


_instance: SkillStore | None = None


def get_skills() -> SkillStore:
    global _instance
    if _instance is None:
        _instance = SkillStore()
    return _instance
