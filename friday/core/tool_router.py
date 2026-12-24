"""Token-efficient dynamic tool routing.

Instead of sending all 44+ built-in and MCP tool schemas on every single LLM call,
send a lean core set plus the top-K tools relevant to the request. A lightweight
`load_tools` meta-tool lets the model pull in any additional tool on demand.

The active tool set is sticky within a task and sorted deterministically, so
provider prompt caching continues to hit across every round of a multi-step loop.
"""
from __future__ import annotations

import re
from typing import Iterable

from friday.core.tools import ToolRegistry

# Registries with this many tools or fewer send everything directly (keeps small tests simple).
DIRECT_THRESHOLD = 12
DEFAULT_TOP_K = 8

# Always-on lean core: handles common single-turn requests with zero extra round-trips.
CORE_TOOLS: tuple[str, ...] = (
    "run_shell",
    "open_app",
    "open_url",
    "web_search",
    "look_at_screen",
    "click",
    "type_text",
    "press_keys",
    "desktop_actions",
    "load_tools",
)

_WORD = re.compile(r"[a-z0-9]{3,}")
_SHORT_KEEP = frozenset({"up", "cp", "mv", "rm", "ls", "cd", "go", "ok"})
_STOP = {
    "the", "and", "for", "you", "with", "that", "this", "what", "can", "please",
    "friday", "have", "are", "was", "from", "into", "your", "about", "there", "here",
    "just", "now", "how", "why", "who", "when", "where", "could", "would", "should",
    "will", "not", "but", "all", "one", "out", "use", "using", "get", "make", "tell",
    "show", "give", "let", "some", "any", "its", "does", "did", "then", "set", "put",
    "run", "new", "old", "way", "see", "say", "may", "too", "also", "very", "like",
    "back", "only", "want", "need", "help", "first", "next", "after", "before", "box",
}
_MIN_SCORE = 2.0  # ignore accidental single doc-word overlap

# Intent keyword groups -> tool names that should be activated together.
_INTENT_GROUPS: tuple[tuple[frozenset[str], tuple[str, ...]], ...] = (
    (frozenset({"timer", "timers", "remind", "reminder", "alarm", "countdown", "minute", "minutes", "hour", "hours"}),
     ("set_timer", "list_timers", "cancel_timers")),
    (frozenset({"weather", "forecast", "temperature", "rain", "raining", "sunny", "cloudy", "humidity", "wind"}),
     ("get_weather",)),
    (frozenset({"math", "maths", "calculate", "compute", "multiply", "divide", "percent", "percentage", "sqrt",
                "average", "sum", "equation", "factorial", "sin", "cos", "tan", "log", "plus", "minus", "times"}),
     ("calculate",)),
    (frozenset({"time", "date", "day", "today", "clock", "weekday"}),
     ("get_time",)),
    (frozenset({"cpu", "ram", "memory", "disk", "storage", "battery", "charge", "charging", "system", "specs", "load"}),
     ("system_info", "list_processes")),
    (frozenset({"process", "processes", "running", "close", "quit", "exit", "kill", "hang", "frozen", "slow", "app"}),
     ("close_app", "list_processes")),
    (frozenset({"volume", "sound", "audio", "loud", "louder", "quiet", "quieter", "silent", "mute", "unmute"}),
     ("set_volume", "media_control")),
    (frozenset({"music", "song", "track", "video", "media", "pause", "resume", "play", "next", "previous", "skip",
                "spotify", "youtube"}),
     ("media_control", "set_volume")),
    (frozenset({"lock", "sleep", "away", "secure"}),
     ("lock_screen",)),
    (frozenset({"clipboard", "copy", "copied", "paste", "pasted"}),
     ("clipboard_read", "clipboard_write", "copy_path")),
    (frozenset({"file", "files", "folder", "folders", "directory", "dir", "find", "locate", "pdf", "doc", "document",
                "invoice", "download", "downloads", "desktop", "rename", "move", "delete", "trash", "remove", "read",
                "write", "create", "edit", "list", "path"}),
     ("find_files", "list_dir", "read_file", "write_file", "open_path", "make_folder", "move_path", "copy_path", "trash_path")),
    (frozenset({"webpage", "website", "url", "link", "page", "article", "http", "https", "browse", "summarize",
                "summarise", "docs", "documentation", "news"}),
     ("read_webpage", "web_search")),
    (frozenset({"screenshot", "capture", "snap", "picture"}),
     ("take_screenshot", "look_at_screen")),
    (frozenset({"scroll", "scrolled", "scrolling", "down", "up"}),
     ("scroll",)),
    (frozenset({"remember", "forget", "recall", "preference", "prefer", "prefers", "favorite", "favourite", "note",
                "fact", "know"}),
     ("remember", "recall", "forget")),
    (frozenset({"skill", "skills", "workflow", "macro", "routine", "repeat", "replay", "shortcut", "save"}),
     ("save_skill", "run_skill", "list_skills", "delete_skill")),
    (frozenset({"tool", "tools", "extension", "extend", "plugin", "ability", "custom"}),
     ("create_tool", "list_tools", "remove_tool")),
)

_MATH_EXPR = re.compile(r"\d+\s*[+\-*/^×÷%]\s*\d+")
_URL_RE = re.compile(r"https?://|\bwww\.", re.I)


def _tokens(text: str) -> set[str]:
    low = (text or "").lower()
    words = {w for w in _WORD.findall(low) if w not in _STOP}
    words.update(w for w in re.findall(r"\b[a-z]{2}\b", low) if w in _SHORT_KEEP)
    return words


def _tool_doc(registry: ToolRegistry, name: str) -> str:
    schema = registry.schema_for(name)
    if not schema:
        return ""
    return schema.get("function", {}).get("description", "")


def score_tool(name: str, description: str, query_tokens: set[str], raw_query: str) -> float:
    """Relevance score for a tool given a query (pure Python, no I/O)."""
    if not query_tokens and not raw_query:
        return 0.0
    score = 0.0
    name_words = _tokens(name.replace("_", " ").replace("-", " "))
    doc_words = _tokens(description)
    score += 3.0 * len(query_tokens & name_words)
    score += 1.0 * len(query_tokens & doc_words)
    raw_low = raw_query.lower()
    if name.lower() in raw_low:
        score += 5.0
    for kw_set, group_tools in _INTENT_GROUPS:
        if name in group_tools and (query_tokens & kw_set):
            score += 4.0 + 0.5 * len(query_tokens & kw_set)
    if name == "calculate" and _MATH_EXPR.search(raw_query):
        score += 6.0
    if name == "read_webpage" and _URL_RE.search(raw_query):
        score += 6.0
    # Boost MCP tools when the user names the server (e.g. "github" for mcp_github_create_issue).
    if name.startswith("mcp_"):
        parts = name.split("_")
        if len(parts) >= 3 and parts[1].lower() in query_tokens:
            score += 5.0
    return score


def select_tools(
    registry: ToolRegistry,
    query: str,
    *,
    top_k: int = DEFAULT_TOP_K,
    sticky: Iterable[str] = (),
    enabled: bool = True,
    core: Iterable[str] = CORE_TOOLS,
) -> list[str]:
    """Return sorted tool names to send to the model for this turn."""
    all_names = registry.names()
    if not enabled or len(all_names) <= DIRECT_THRESHOLD:
        return all_names

    available = set(all_names)
    chosen = {n for n in core if n in available}
    chosen.update(n for n in sticky if n in available)

    q_tokens = _tokens(query)
    scored: list[tuple[float, str]] = []
    for name in all_names:
        if name in chosen:
            continue
        s = score_tool(name, _tool_doc(registry, name), q_tokens, query)
        if s >= _MIN_SCORE:
            scored.append((s, name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    for _, name in scored[: max(0, top_k)]:
        chosen.add(name)
    return sorted(chosen)


def search_tools(registry: ToolRegistry, query: str, limit: int = 12) -> list[tuple[str, str]]:
    """Find matching tools (name, short first-line description) for the load_tools meta-tool."""
    q_tokens = _tokens(query)
    ranked: list[tuple[float, str, str]] = []
    for name in registry.names():
        if name == "load_tools":
            continue
        doc = _tool_doc(registry, name)
        short = doc.splitlines()[0].strip() if doc else name
        if len(short) > 100:
            short = short[:97] + "..."
        s = score_tool(name, doc, q_tokens, query)
        if not query.strip() or s > 0:
            ranked.append((s, name, short))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [(n, d) for _, n, d in ranked[: max(1, limit)]]
