"""Tools for saving and replaying skills."""
from __future__ import annotations

import json
import threading

from friday.core import events
from friday.core.permissions import audit
from friday.core.skills import META_TOOLS, NAME_RE, fill, get_skills, is_failure, parametrize
from friday.core.tools import registry, tool

_stop = threading.Event()
events.bus.subscribe("stop", lambda _=None: _stop.set())


def _parse_steps(raw: str) -> tuple[list[dict] | None, str]:
    try:
        steps = json.loads(raw)
    except ValueError:
        return None, "steps must be a JSON list."
    if not isinstance(steps, list) or not steps:
        return None, "steps must be a non-empty JSON list."
    clean = []
    for i, step in enumerate(steps, 1):
        if not isinstance(step, dict) or "tool" not in step:
            return None, f"Step {i} needs a 'tool' field."
        args = step.get("args", {})
        if not isinstance(args, dict):
            return None, f"Step {i}: 'args' must be an object."
        clean.append({"tool": step["tool"], "args": dict(args)})
    return clean, ""


@tool
def save_skill(name: str, description: str, parameters: str = "{}", steps: str = "") -> str:
    """Save a sequence of tool calls that worked as a reusable skill. By default it saves the successful tool calls from your most recent task; pass `steps` (JSON list of {"tool": ..., "args": {...}}) to define them yourself. `parameters` is a JSON object mapping a parameter name to the example value used in the steps, e.g. {"city": "Paris"}, so the skill can be replayed with other values. `description` should say what it does and when to use it."""
    if not NAME_RE.fullmatch(name):
        return "Rejected: name must be lowercase letters, digits and underscores (3-41 characters)."
    store = get_skills()
    if steps:
        parsed, err = _parse_steps(steps)
        if err:
            return f"Rejected: {err}"
    else:
        parsed = [{"tool": c["tool"], "args": dict(c["args"])} for c in store.last_calls]
        if not parsed:
            return "Rejected: there is no recent task with successful tool calls to save."
    try:
        params = json.loads(parameters or "{}")
        assert isinstance(params, dict)
    except (ValueError, AssertionError):
        return "Rejected: parameters must be a JSON object."

    names = set(registry.names())
    for i, step in enumerate(parsed, 1):
        if step["tool"] in META_TOOLS:
            return f"Rejected: step {i} uses '{step['tool']}', which cannot be part of a skill."
        if step["tool"] not in names:
            return f"Rejected: step {i} uses unknown tool '{step['tool']}'."
    err = parametrize(parsed, params)
    if err:
        return f"Rejected: {err}"

    store.save(name, description.strip(), params, parsed)
    audit("save_skill", name, f"{len(parsed)} steps")
    param_txt = f" Parameters: {', '.join(params)}." if params else ""
    return f"Skill '{name}' saved with {len(parsed)} step(s).{param_txt}"


@tool
def run_skill(name: str, arguments: str = "{}") -> str:
    """Run a saved skill by name. `arguments` is a JSON object with a value for each of the skill's parameters. Each step goes through the normal tools, so permission checks still apply."""
    store = get_skills()
    skill = store.get(name)
    if skill is None:
        return f"Error: no skill called '{name}'. Use list_skills."
    try:
        args = json.loads(arguments or "{}")
        assert isinstance(args, dict)
    except (ValueError, AssertionError):
        return "Error: arguments must be a JSON object."
    steps, err = fill(skill["steps"], args, skill["params"])
    if err:
        return f"Error: {err}"

    _stop.clear()
    results = []
    for i, step in enumerate(steps, 1):
        if _stop.is_set():
            store.record_run(name, False)
            return f"Cancelled before step {i} of {len(steps)}."
        result = registry.call(step["tool"], step["args"])
        results.append(f"{step['tool']}: {result[:200]}")
        if is_failure(result):
            store.record_run(name, False)
            return f"Skill '{name}' failed at step {i} of {len(steps)} ({step['tool']}): {result[:300]}"
    store.record_run(name, True)
    return f"Skill '{name}' finished. " + " | ".join(results)


@tool
def list_skills() -> str:
    """List saved skills with their parameters and track record."""
    skills = get_skills().all()
    if not skills:
        return "No skills saved yet."
    return "\n".join(
        f"{s['name']}({', '.join(s['params'])}): {s['description']} [{s['successes']}/{s['uses']} ok, score {s['score']}]"
        for s in skills)


@tool
def delete_skill(name: str) -> str:
    """Delete a saved skill."""
    return "Deleted." if get_skills().delete(name) else f"No skill called '{name}'."
