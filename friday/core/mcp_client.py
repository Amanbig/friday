"""MCP (Model Context Protocol) servers: their tools become Friday's tools.

Servers are listed in config.toml under [mcp.servers.<name>]:

    [mcp.servers.files]                  # a local server Friday starts (talks over stdin/stdout)
    command = "npx"
    args = ["-y", "@modelcontextprotocol/server-filesystem", "~/Documents"]
    env = { SOME_KEY = "${SOME_KEY}" }   # ${VAR} is read from your environment or ~/.config/friday/.env

    [mcp.servers.remote]                 # a server on the network (Streamable HTTP)
    url = "https://example.com/mcp"
    headers = { Authorization = "Bearer ${REMOTE_TOKEN}" }

Each has `enabled` (Friday may use it) and `confirm`: "destructive" (default) asks before any tool that the
server doesn't mark read-only or non-destructive, "always" asks before every tool. A tool is offered to the
model as mcp_<server>_<tool>.

The SDK is async, so every server runs as a task on one event loop in a background thread; tool calls from
the brain's thread wait on it. A server that fails to start is reported in Settings and never stops Friday.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import shlex
import threading
from dataclasses import dataclass, field
from typing import Any

from friday.core import config, errors, paths
from friday.core.permissions import audit, authorize
from friday.core.tools import registry

CONNECT_TIMEOUT_S = 60       # `npx -y` downloads the server the first time, which can take a while
CALL_TIMEOUT_S = 120
STOP_TIMEOUT_S = 5
MAX_RESULT_CHARS = 12000
MAX_TOOLS_PER_SERVER = 60    # providers limit how many tools one request may carry (OpenAI: 128 in total)
CONFIRM_MODES = ("destructive", "always")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,29}")
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_TOOL_NAME_OK = re.compile(r"[^a-zA-Z0-9_-]")


# ---- configuration --------------------------------------------------------------------------------------
def server_specs(data: dict | None = None) -> dict[str, dict]:
    """The [mcp.servers.*] tables, with defaults filled in. Invalid entries are kept, so Settings can show them."""
    data = data if data is not None else config.read_config()
    servers = data.get("mcp", {}).get("servers", {})
    out = {}
    for name, raw in servers.items():
        if not isinstance(raw, dict):
            continue
        spec = {
            "command": str(raw.get("command", "")).strip(),
            "args": [str(a) for a in raw.get("args", [])] if isinstance(raw.get("args"), list) else [],
            "env": {str(k): str(v) for k, v in dict(raw.get("env", {})).items()} if isinstance(raw.get("env"), dict) else {},
            "url": str(raw.get("url", "")).strip(),
            "headers": {str(k): str(v) for k, v in dict(raw.get("headers", {})).items()}
            if isinstance(raw.get("headers"), dict) else {},
            "enabled": raw.get("enabled", True) is not False,
            "confirm": raw.get("confirm", "destructive") if raw.get("confirm") in CONFIRM_MODES else "destructive",
        }
        out[str(name)] = spec
    return out


def spec_error(name: str, spec: dict) -> str | None:
    if not NAME_RE.fullmatch(name):
        return "Names are up to 30 letters, digits, '-' or '_'."
    if spec.get("url") and spec.get("command"):
        return "Give either a command or a URL, not both."
    if spec.get("url"):
        if not re.match(r"https?://[^\s/]+", spec["url"]):
            return "The URL must start with http:// or https://."
        return None
    if not spec.get("command"):
        return "Give the command that starts the server, or its URL."
    return None


def target_text(spec: dict) -> str:
    """How a server is shown and typed in Settings: its URL, or its command line."""
    if spec.get("url"):
        return spec["url"]
    return shlex.join([spec.get("command", ""), *spec.get("args", [])]).strip()


def parse_target(text: str) -> dict:
    """The inverse of target_text: a URL, or a command line split like a shell would (quotes allowed)."""
    text = text.strip()
    if re.match(r"https?://", text, re.I):
        return {"url": text, "command": "", "args": []}
    parts = shlex.split(text, posix=os.name != "nt") if text else []
    if os.name == "nt":  # Windows paths keep their backslashes; drop the quotes around "C:\\Program Files\\..."
        parts = [p[1:-1] if len(p) > 1 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return {"url": "", "command": parts[0] if parts else "", "args": parts[1:]}


def _expand(value: str) -> str:
    """${VAR} from the environment (which includes ~/.config/friday/.env). Unknown variables become empty."""
    return _VAR.sub(lambda m: os.environ.get(m.group(1), ""), value)


# ---- tool naming, schemas and results ---------------------------------------------------------------------
def tool_name(server: str, tool: str, taken: set[str]) -> str:
    """mcp_<server>_<tool>, limited to what every provider accepts: [a-zA-Z0-9_-], at most 64 characters."""
    name = _TOOL_NAME_OK.sub("_", f"mcp_{server}_{tool}")
    if len(name) > 64 or name in taken:
        digest = hashlib.sha1(f"{server}/{tool}".encode()).hexdigest()[:6]
        name = f"{name[:57]}_{digest}"
    return name


_DROP_KEYS = {"$schema", "$id", "additionalProperties", "examples", "$comment"}  # invalid or token-bloating metadata
MAX_SCHEMA_DESC_CHARS = 220


def clean_schema(schema: Any) -> dict:
    def clean(node: Any, in_properties: bool = False) -> Any:
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                # Never drop parameter names inside a "properties" mapping (e.g. a real param named "title").
                if not in_properties and (k in _DROP_KEYS or k == "title"):
                    continue
                if not in_properties and k == "description" and isinstance(v, str) and len(v) > MAX_SCHEMA_DESC_CHARS:
                    out[k] = v[: MAX_SCHEMA_DESC_CHARS - 3].rstrip() + "..."
                else:
                    out[k] = clean(v, in_properties=(k == "properties" and not in_properties))
            return out
        if isinstance(node, list):
            return [clean(v, in_properties=False) for v in node]
        return node

    out = clean(schema) if isinstance(schema, dict) else {}
    out["type"] = "object"
    out.setdefault("properties", {})
    return out


def needs_confirmation(annotations: Any, mode: str) -> bool:
    """Ask first unless the server says the tool only reads, or explicitly says it destroys nothing.
    MCP's own default for a tool without these hints is "may be destructive", so those ask too."""
    if mode == "always":
        return True
    if annotations is None:
        return True
    if getattr(annotations, "read_only_hint", None) is True:
        return False
    return getattr(annotations, "destructive_hint", None) is not False


def format_result(result: Any) -> str:
    parts = []
    for block in getattr(result, "content", None) or []:
        kind = getattr(block, "type", "")
        if kind == "text":
            parts.append(str(getattr(block, "text", "")))
        elif kind == "resource":
            res = getattr(block, "resource", None)
            parts.append(str(getattr(res, "text", None) or f"[file {getattr(res, 'uri', '')}]"))
        elif kind == "resource_link":
            parts.append(f"[link {getattr(block, 'uri', '')}]")
        elif kind in ("image", "audio"):
            parts.append(f"[{kind} not shown]")
    structured = getattr(result, "structured_content", None)
    if not parts and structured is not None:
        parts.append(json.dumps(structured, default=str))
    text = "\n".join(p for p in parts if p).strip() or "(no output)"
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + f"\n[... {len(text) - MAX_RESULT_CHARS} more characters cut]"
    return f"Error: {text}" if getattr(result, "is_error", False) else text


# ---- running servers ------------------------------------------------------------------------------------
@dataclass
class Server:
    name: str
    spec: dict
    status: str = "starting"       # starting | connected | error | stopped
    error: str = ""
    tools: list[str] = field(default_factory=list)   # Friday's names for its tools
    log_start: int = -1            # where this run's output starts in logs/mcp-<name>.log (local servers)
    client: Any = None
    task: Any = None
    stop_event: Any = None

    def key(self) -> str:
        return json.dumps(self.spec, sort_keys=True)


def _describe(exc: BaseException) -> str:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:  # anyio wraps errors in groups
        exc = exc.exceptions[0]
    if isinstance(exc, FileNotFoundError):
        return f"Command not found: {exc.filename or exc}"
    if type(exc).__name__ in ("ConnectError", "ConnectTimeout"):
        return "I can't reach it. Check the URL and that the server is running."
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}"[:200] if text else type(exc).__name__


def _last_output(path, start: int, limit: int = 300) -> str:
    """The end of what a local server printed since `start` (why it failed, usually)."""
    try:
        with open(path, "rb") as f:
            f.seek(start)
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    text = " ".join(text.split())
    return text if len(text) <= limit else "..." + text[-limit:]


class Manager:
    def __init__(self, connect_timeout: float = CONNECT_TIMEOUT_S) -> None:
        self.connect_timeout = connect_timeout
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.servers: dict[str, Server] = {}

    # ---- the event loop thread ----
    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(target=self._loop.run_forever, daemon=True, name="mcp")
                self._thread.start()
            return self._loop

    def _run(self, coro, timeout: float):
        return asyncio.run_coroutine_threadsafe(coro, self._ensure_loop()).result(timeout)

    # ---- public API (any thread) ----
    def apply(self, data: dict | None = None) -> None:
        """Start, restart or stop servers to match the config. Doesn't wait for them to connect."""
        try:
            config.load_env()
            specs = server_specs(data)
        except Exception as exc:
            errors.report("mcp", exc)
            return
        wanted = {n: s for n, s in specs.items() if s["enabled"] and spec_error(n, s) is None}
        for name, server in list(self.servers.items()):
            if name not in wanted or server.key() != json.dumps(wanted[name], sort_keys=True):
                self._stop(name)
        for name, spec in wanted.items():
            if name not in self.servers:
                self._start(name, spec)

    def stop_all(self) -> None:
        for name in list(self.servers):
            self._stop(name)

    def wait_until_ready(self, timeout: float | None = None) -> None:
        """Block until every server has connected or failed (tests and --selftest)."""
        import time

        end = time.monotonic() + (timeout if timeout is not None else self.connect_timeout + 5)
        while time.monotonic() < end and any(s.status == "starting" for s in self.servers.values()):
            time.sleep(0.05)

    def status(self) -> dict[str, dict]:
        return {n: {"status": s.status, "error": s.error, "tools": len(s.tools)} for n, s in self.servers.items()}

    # ---- internals ----
    def _start(self, name: str, spec: dict) -> None:
        loop = self._ensure_loop()
        server = Server(name, spec)
        self.servers[name] = server

        def begin() -> None:
            server.stop_event = asyncio.Event()
            server.task = loop.create_task(self._serve(server))
            loop.call_later(self.connect_timeout, self._connect_timeout, server)

        loop.call_soon_threadsafe(begin)

    def _connect_timeout(self, server: Server) -> None:
        if server.status == "starting" and server.task:
            server.error = f"It didn't answer within {self.connect_timeout:g} seconds."
            server.task.cancel()

    def _stop(self, name: str) -> None:
        server = self.servers.pop(name, None)
        if server is None:
            return
        for tool in server.tools:
            registry.unregister(tool)
        server.tools = []

        async def stop() -> None:
            if server.stop_event is not None:
                server.stop_event.set()
            if server.task is not None:
                try:
                    await asyncio.wait_for(asyncio.shield(server.task), STOP_TIMEOUT_S)
                except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                    server.task.cancel()

        try:
            self._run(stop(), STOP_TIMEOUT_S + 2)
        except Exception:
            pass
        server.status = "stopped"

    def _transport(self, server: Server):
        from mcp import StdioServerParameters
        from mcp.client.stdio import stdio_client
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        spec = server.spec
        if spec["url"]:
            headers = {k: _expand(v) for k, v in spec["headers"].items()}
            return streamable_http_client(spec["url"], http_client=create_mcp_http_client(headers=headers)), None
        paths.logs_dir().mkdir(parents=True, exist_ok=True)
        # The server's own messages go to a log file: a packaged Windows app has no console to print them to.
        errlog = open(paths.logs_dir() / f"mcp-{server.name}.log", "a", encoding="utf-8", errors="replace")
        errlog.write(f"--- starting {target_text(spec)}\n")
        errlog.flush()
        server.log_start = errlog.tell()
        params = StdioServerParameters(
            command=os.path.expanduser(_expand(spec["command"])),
            args=[os.path.expanduser(_expand(a)) if a.startswith("~") else _expand(a) for a in spec["args"]],
            env={k: _expand(v) for k, v in spec["env"].items()} or None,
            encoding_error_handler="replace")
        return stdio_client(params, errlog=errlog), errlog

    async def _serve(self, server: Server) -> None:
        from mcp import Client
        from mcp.types import Implementation

        from friday.cli import _version

        errlog = None
        try:
            transport, errlog = self._transport(server)
            async with Client(transport, read_timeout_seconds=CALL_TIMEOUT_S,
                              client_info=Implementation(name="friday", version=_version())) as client:
                tools, cursor = [], None
                while True:
                    page = await client.list_tools(cursor=cursor)
                    tools.extend(page.tools)
                    cursor = page.next_cursor
                    if not cursor or len(tools) >= MAX_TOOLS_PER_SERVER:
                        break
                server.client = client
                self._register(server, tools[:MAX_TOOLS_PER_SERVER])
                server.status = "connected"
                errors.log_info(f"MCP server {server.name}: {len(server.tools)} tools")
                await server.stop_event.wait()
        except asyncio.CancelledError:
            if server.status == "starting":
                server.status = "error"
                server.error = server.error or "Stopped while connecting."
        except BaseException as exc:  # noqa: BLE001  (anything a server does must not take Friday down)
            server.status = "error"
            server.error = _describe(exc)
            errors.report("mcp", f"The {server.name} MCP server failed: {server.error}")
        finally:
            for tool in server.tools:
                registry.unregister(tool)
            server.tools = []
            server.client = None
            if server.status == "connected":
                server.status = "stopped"
            if errlog:
                errlog.close()
            if server.status == "error" and server.log_start >= 0:
                said = _last_output(paths.logs_dir() / f"mcp-{server.name}.log", server.log_start)
                if said:
                    server.error = f"{server.error} Its last output: {said}"

    def _register(self, server: Server, tools: list) -> None:
        taken = set(registry.names())
        for t in tools:
            name = tool_name(server.name, t.name, taken)
            taken.add(name)
            description = (t.description or t.title or t.name).strip()
            schema = {"type": "function", "function": {
                "name": name,
                "description": f"{description[:1000]} (tool '{t.name}' from the {server.name} MCP server)",
                "parameters": clean_schema(t.input_schema)}}
            registry.register(self._wrapper(server, name, t), schema)
            server.tools.append(name)

    def _wrapper(self, server: Server, name: str, t: Any):
        manager = self
        label = (getattr(t.annotations, "title", None) if t.annotations else None) or t.title or t.name

        def call(**arguments: Any) -> str:
            if server.client is None or server.status != "connected":
                return f"Error: the {server.name} MCP server isn't connected ({server.error or server.status})."
            if needs_confirmation(t.annotations, server.spec["confirm"]):
                shown = ", ".join(f"{k.replace('_', ' ')}: {v if isinstance(v, str) else json.dumps(v, default=str)}"
                                  for k, v in arguments.items())
                shown = shown if len(shown) <= 160 else shown[:157] + "..."
                what = f"use {label.replace('_', ' ')} on the {server.name} server" + (f" ({shown})" if shown else "")
                if not authorize(what):
                    return "The user declined."
            audit("mcp", f"{server.name}/{t.name}", "call")
            try:
                result = manager._run(server.client.call_tool(t.name, arguments), CALL_TIMEOUT_S + 5)
            except TimeoutError:
                return f"Error: {server.name} didn't answer within {CALL_TIMEOUT_S} seconds."
            except Exception as exc:
                return f"Error from the {server.name} MCP server: {_describe(exc)}"
            return format_result(result)

        call.__name__ = name
        return call


manager = Manager()
