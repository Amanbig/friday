"""Self-extension: Friday writes, tests, saves and registers new tools.

Pipeline: static check (never executes the code) -> sandboxed test run -> user approval
-> save to generated/ -> git commit -> register. Generated tools always run in a subprocess.
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from friday.core import paths
from friday.core import proc as proc_util
from friday.core.permissions import audit, authorize
from friday.core.tools import registry, tool

GENERATED = paths.tools_dir()  # ~/.local/share/friday/tools, its own private git repo
RUNNER = Path(__file__).with_name("sandbox_runner.py")
NAME_RE = re.compile(r"[a-z][a-z0-9_]{2,40}")
CALL_TIMEOUT = 60
_TYPES = {"str": "string", "int": "integer", "float": "number", "bool": "boolean", "list": "array", "dict": "object"}
_ALLOWED_ANN = set(_TYPES)

# What the code can do, shown to the user when asking for approval.
_CAPABILITIES = {
    "run other programs": {"subprocess", "system", "popen", "spawn", "exec", "eval"},
    "change or delete files": {"remove", "unlink", "rmtree", "rmdir", "rename", "replace", "write_text", "write_bytes", "move"},
    "use the network": {"requests", "urllib", "socket", "http", "httpx", "aiohttp", "smtplib", "ftplib"},
}

_generated_names: set[str] = set()


def validate(name: str, code: str) -> tuple[str | None, set[str]]:
    """Static checks. Returns (error, capabilities). Never executes the code."""
    if not NAME_RE.fullmatch(name):
        return "Name must be lowercase letters, digits and underscores, 3-41 characters, starting with a letter.", set()
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"Syntax error on line {exc.lineno}: {exc.msg}", set()

    func = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            if node.name == name:
                func = node
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            pass
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            pass  # module docstring
        elif isinstance(node, ast.Assign):
            try:
                ast.literal_eval(node.value)
            except ValueError:
                return f"Line {node.lineno}: module-level assignments must be plain constants.", set()
        else:
            return f"Line {node.lineno}: only imports, constants and function definitions are allowed at module level.", set()

    if func is None:
        return f"The code must define a function named {name}.", set()
    if not ast.get_docstring(func):
        return "The function needs a docstring describing what it does.", set()
    if func.args.vararg or func.args.kwarg or func.args.kwonlyargs:
        return "Use plain named parameters only (no *args or **kwargs).", set()
    for arg in func.args.args:
        ann = arg.annotation
        if not (isinstance(ann, ast.Name) and ann.id in _ALLOWED_ANN):
            return f"Parameter '{arg.arg}' needs a type annotation: one of {', '.join(sorted(_ALLOWED_ANN))}.", set()

    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    used |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            used |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            used.add(n.module.split(".")[0])
        elif isinstance(n, ast.Call) and getattr(n.func, "id", "") == "open":
            mode = ast.unparse(n.args[1]) if len(n.args) > 1 else ""
            if any(c in mode for c in "wax+"):
                used.add("write_bytes")
    caps = {cap for cap, words in _CAPABILITIES.items() if used & words}
    return None, caps


def _summary(code: str, name: str) -> str:
    """First line of the tool's docstring, without trailing period."""
    for node in ast.parse(code).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return (ast.get_docstring(node) or "").splitlines()[0].rstrip(".")
    return ""


def _run_sandbox(path: Path, name: str, mode: str, args: dict | None = None, timeout: int = CALL_TIMEOUT) -> dict:
    with tempfile.TemporaryDirectory(prefix="friday_sbx_") as scratch:
        frozen = getattr(sys, "frozen", False)
        result_file = Path(scratch) / "result.json"
        if frozen:
            # Packaged build: re-run this executable in sandbox mode, passing data through files
            # (a windowed app on Windows may have no usable stdin/stdout).
            args_file = Path(scratch) / "args.json"
            args_file.write_text(json.dumps(args or {}), encoding="utf-8")
            cmd = [sys.executable, "--sandbox-run", str(path), name, mode, str(args_file), str(result_file)]
            stdin_data = None
        else:
            cmd = [sys.executable, "-I", str(RUNNER), str(path), name, mode]
            stdin_data = json.dumps(args or {})
        code, output = proc_util.run(cmd, timeout=timeout, cwd=scratch, input_text=stdin_data)
        if code is None:
            return {"ok": False, "error": f"Timed out after {timeout}s."}
        if frozen and result_file.exists():
            return json.loads(result_file.read_text(encoding="utf-8"))
    lines = [ln for ln in output.strip().splitlines() if ln.strip()]
    try:
        return json.loads(lines[-1])
    except (IndexError, json.JSONDecodeError):
        return {"ok": False, "error": (output.strip() or "No output from tool.")[-500:]}


def _make_wrapper(path: Path, name: str, doc: str) -> Callable[..., Any]:
    def wrapper(**kwargs: Any) -> Any:
        res = _run_sandbox(path, name, "call", kwargs)
        if not res["ok"]:
            raise RuntimeError(res["error"])
        return res["result"]

    wrapper.__name__ = name
    wrapper.__doc__ = doc
    return wrapper


def _param_schema(type_name: str) -> dict:
    kind = _TYPES.get(type_name, "string")
    return {"type": kind, "items": {"type": "string"}} if kind == "array" else {"type": kind}  # strict APIs need items


def _register(path: Path, name: str) -> str | None:
    """Register a saved tool. Returns an error string, or None on success."""
    desc = _run_sandbox(path, name, "describe", timeout=30)
    if not desc["ok"]:
        return desc["error"]
    info = desc["result"]
    schema = {
        "type": "function",
        "function": {
            "name": name,
            "description": info["doc"] or name,
            "parameters": {
                "type": "object",
                "properties": {p["name"]: _param_schema(p["type"]) for p in info["params"]},
                **({"required": req} if (req := [p["name"] for p in info["params"] if p["required"]]) else {}),
            },
        },
    }
    registry.register(_make_wrapper(path, name, info["doc"]), schema)
    _generated_names.add(name)
    return None


def _git(*args: str) -> None:
    # Fixed identity so commits work even if the user has no global git config.
    subprocess.run(["git", "-c", "user.name=Friday", "-c", "user.email=friday@localhost", *args],
                   cwd=GENERATED, check=True, capture_output=True)


def _git_commit(files: list[Path], message: str) -> str:
    """Commit to the private tools repo (created on first use). Never touches any other repo."""
    try:
        GENERATED.mkdir(parents=True, exist_ok=True)
        if not (GENERATED / ".git").exists():
            _git("init", "-q")
        rel = [str(p.relative_to(GENERATED)) for p in files]
        _git("add", "-A", "--", *rel)
        _git("commit", "-q", "-m", message, "--", *rel)
        return "committed to git"
    except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
        return "saved (git commit failed)"


def load_generated() -> list[str]:
    """Register every saved tool. Call once at startup."""
    loaded = []
    for path in sorted(GENERATED.glob("*.py")):
        if NAME_RE.fullmatch(path.stem) and _register(path, path.stem) is None:
            loaded.append(path.stem)
    return loaded


@tool
def create_tool(name: str, code: str, test_args: str = "{}") -> str:
    """Create a NEW tool when no existing tool can do what the user asked. `code` is Python source defining one function called `name`, with a docstring and type-annotated parameters (str, int, float, bool, list, dict), returning a string. Only imports, constants and that function are allowed at module level. `test_args` is a JSON object of arguments used to test it once."""
    error, caps = validate(name, code)
    if error:
        return f"Rejected: {error} Fix it and call create_tool again."
    try:
        parsed_args = json.loads(test_args or "{}")
        assert isinstance(parsed_args, dict)
    except (ValueError, AssertionError):
        return "Rejected: test_args must be a JSON object."

    GENERATED.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".py", prefix=f"{name}_", delete=False, encoding="utf-8") as tmp:
        tmp.write(code)
    candidate = Path(tmp.name)
    try:
        test = _run_sandbox(candidate, name, "call", parsed_args)
    finally:
        candidate.unlink(missing_ok=True)
    if not test["ok"]:
        return f"Test failed: {test['error']} Fix the code and call create_tool again."

    existing = name in registry.names()
    if existing and name not in _generated_names:
        return f"Rejected: '{name}' is a built-in tool. Choose another name."
    first_line = _summary(code, name)
    warning = f" It can {' and '.join(sorted(caps))}." if caps else ""
    verb = "replace my tool" if existing else "add a new ability"
    if not authorize(f"{verb} called {name.replace('_', ' ')}. {first_line}.{warning}"):
        audit("create_tool", name, "declined")
        return "The user declined."

    path = GENERATED / f"{name}.py"
    path.write_text(code, encoding="utf-8")
    err = _register(path, name)
    if err:
        path.unlink(missing_ok=True)
        return f"Registration failed: {err}"
    status = _git_commit([path], f"feat(generated): {'update' if existing else 'add'} tool {name}")
    audit("create_tool", name, status)
    return f"Tool '{name}' created ({status}). Test returned: {str(test['result'])[:200]}. You can call it now."


@tool
def remove_tool(name: str) -> str:
    """Remove a tool that Friday created earlier. Asks the user first."""
    path = GENERATED / f"{name}.py"
    if name not in _generated_names or not path.exists():
        return f"'{name}' is not a generated tool."
    if not authorize(f"remove my tool called {name.replace('_', ' ')}"):
        return "The user declined."
    path.unlink()
    registry.unregister(name)
    _generated_names.discard(name)
    return f"Removed {name} ({_git_commit([path], f'chore(generated): remove tool {name}')})."


@tool
def list_tools() -> str:
    """List every tool Friday has, marking the ones it created itself."""
    return ", ".join(f"{n}{' (generated)' if n in _generated_names else ''}" for n in registry.names())


@tool
def load_tools(query: str) -> str:
    """Find and activate additional tools by keyword (e.g. 'timer', 'weather', 'file', 'clipboard', 'memory', 'skill', 'mcp_github'). Activated tools become callable on the next step."""
    from friday.core import tool_router

    hits = tool_router.search_tools(registry, query, limit=10)
    if not hits:
        return f"No tools matched '{query}'. Available: {', '.join(registry.names())}"
    lines = [f"- {name}: {desc}" for name, desc in hits]
    return "Activated tools:\n" + "\n".join(lines)
