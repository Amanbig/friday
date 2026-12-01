"""Long-term memory: facts about the user, plus an episode log with reward signals.

Everything lives in one SQLite file. Search uses FTS5 (no embedding model needed).
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / "memory" / "friday.db"
_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = {"the", "and", "for", "you", "with", "that", "this", "what", "can", "please", "friday", "open", "have", "are", "was"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY, ts REAL, text TEXT UNIQUE);
CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(text, content='facts', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS facts_ai AFTER INSERT ON facts BEGIN
  INSERT INTO facts_fts(rowid, text) VALUES (new.id, new.text); END;
CREATE TRIGGER IF NOT EXISTS facts_ad AFTER DELETE ON facts BEGIN
  INSERT INTO facts_fts(facts_fts, rowid, text) VALUES ('delete', old.id, old.text); END;

CREATE TABLE IF NOT EXISTS episodes (
  id INTEGER PRIMARY KEY, ts REAL, user_text TEXT, reply TEXT, tools TEXT,
  reward INTEGER DEFAULT 0, comment TEXT DEFAULT '');
CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts USING fts5(user_text, content='episodes', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS episodes_ai AFTER INSERT ON episodes BEGIN
  INSERT INTO episodes_fts(rowid, user_text) VALUES (new.id, new.user_text); END;
"""


def _query(text: str) -> str:
    """Turn free text into a safe FTS5 OR query ('' if nothing useful)."""
    words = [w for w in _WORD.findall(text.lower()) if w not in _STOP]
    return " OR ".join(dict.fromkeys(words))


class Memory:
    def __init__(self, path: Path | str = DB_PATH) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)

    # ---- facts -----------------------------------------------------------
    def add_fact(self, text: str) -> int:
        text = text.strip()
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO facts(ts, text) VALUES (?, ?)", (time.time(), text))
            return self._db.execute("SELECT id FROM facts WHERE text = ?", (text,)).fetchone()[0]

    def search_facts(self, query: str, k: int = 5) -> list[tuple[int, str]]:
        q = _query(query)
        if not q:
            return []
        with self._lock:
            return self._db.execute(
                "SELECT f.id, f.text FROM facts_fts JOIN facts f ON f.id = facts_fts.rowid "
                "WHERE facts_fts MATCH ? ORDER BY rank LIMIT ?", (q, k)).fetchall()

    def recent_facts(self, k: int = 10) -> list[tuple[int, str]]:
        with self._lock:
            return self._db.execute("SELECT id, text FROM facts ORDER BY id DESC LIMIT ?", (k,)).fetchall()

    def delete_fact(self, fact_id: int) -> bool:
        with self._lock, self._db:
            return self._db.execute("DELETE FROM facts WHERE id = ?", (fact_id,)).rowcount > 0

    # ---- episodes and rewards -------------------------------------------
    def log_episode(self, user_text: str, reply: str, tools: list[str]) -> int:
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT INTO episodes(ts, user_text, reply, tools) VALUES (?, ?, ?, ?)",
                (time.time(), user_text, reply, json.dumps(tools)))
            return cur.lastrowid

    def rate_last(self, reward: int, comment: str = "", max_age_s: float = 300) -> bool:
        """Attach a reward (+1 / -1) to the most recent episode, if it's recent enough."""
        with self._lock, self._db:
            row = self._db.execute("SELECT id, ts FROM episodes ORDER BY id DESC LIMIT 1").fetchone()
            if not row or time.time() - row[1] > max_age_s:
                return False
            self._db.execute("UPDATE episodes SET reward = ?, comment = ? WHERE id = ?", (reward, comment[:300], row[0]))
            return True

    def experience_for(self, user_text: str, k: int = 3) -> list[dict]:
        """Past rated episodes similar to this request (best-rated and worst-rated first)."""
        q = _query(user_text)
        if not q:
            return []
        with self._lock:
            rows = self._db.execute(
                "SELECT e.user_text, e.reply, e.tools, e.reward, e.comment FROM episodes_fts "
                "JOIN episodes e ON e.id = episodes_fts.rowid "
                "WHERE episodes_fts MATCH ? AND e.reward != 0 ORDER BY rank LIMIT ?", (q, k)).fetchall()
        return [{"user": u, "reply": r, "tools": json.loads(t), "reward": w, "comment": c} for u, r, t, w, c in rows]

    def stats(self) -> dict:
        with self._lock:
            n, pos, neg = self._db.execute(
                "SELECT COUNT(*), SUM(reward > 0), SUM(reward < 0) FROM episodes").fetchone()
            facts = self._db.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
        return {"episodes": n, "positive": pos or 0, "negative": neg or 0, "facts": facts}


_instance: Memory | None = None


def get_memory() -> Memory:
    global _instance
    if _instance is None:
        _instance = Memory()
    return _instance
