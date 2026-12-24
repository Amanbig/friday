"""Tool registry. A tool is a plain Python function; its schema comes from type hints."""
from __future__ import annotations

import inspect
import json
from typing import Any, Callable, get_type_hints

from friday.core.permissions import audit

_JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Callable[..., Any]] = {}
        self._schemas: dict[str, dict] = {}

    def register(self, fn: Callable[..., Any], schema: dict | None = None) -> Callable[..., Any]:
        """Register a function. Pass `schema` to override the one derived from type hints."""
        self._tools[fn.__name__] = fn
        if schema is not None:
            self._schemas[fn.__name__] = schema
        else:
            self._schemas.pop(fn.__name__, None)
        return fn

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)
        self._schemas.pop(name, None)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def schema_for(self, name: str) -> dict | None:
        fn = self._tools.get(name)
        if fn is None:
            return None
        return self._schemas.get(name) or self._schema(fn)

    def schemas(self) -> list[dict]:
        return [self._schemas.get(n) or self._schema(self._tools[n]) for n in sorted(self._tools)]

    def schemas_for(self, names: list[str] | set[str]) -> list[dict]:
        return [s for n in sorted(names) if (s := self.schema_for(n)) is not None]

    def call(self, name: str, arguments: str | dict) -> str:
        """Run a tool and always return a string (errors included) for the model."""
        fn = self._tools.get(name)
        if fn is None:
            return f"Error: unknown tool '{name}'. Available: {', '.join(self.names())}"
        try:
            args = json.loads(arguments) if isinstance(arguments, str) and arguments else (arguments or {})
            result = fn(**args)
        except Exception as exc:
            audit("tool", f"{name} {arguments}", f"error: {exc}")
            return f"Error running {name}: {type(exc).__name__}: {exc}"
        out = result if isinstance(result, str) else json.dumps(result, default=str)
        # File names that aren't valid UTF-8 come back from the OS as lone surrogates, which can't be sent to a
        # provider. Show them as "?" instead.
        out = out.encode("utf-8", "replace").decode("utf-8")
        audit("tool", f"{name} {arguments}", out[:100])
        return out

    @staticmethod
    def _schema(fn: Callable[..., Any]) -> dict:
        hints = get_type_hints(fn)
        props: dict[str, dict] = {}
        required: list[str] = []
        for pname, param in inspect.signature(fn).parameters.items():
            kind = _JSON_TYPES.get(hints.get(pname, str), "string")
            props[pname] = {"type": kind, "items": {"type": "string"}} if kind == "array" else {"type": kind}
            if param.default is inspect.Parameter.empty:
                required.append(pname)
        return {
            "type": "function",
            "function": {
                "name": fn.__name__,
                "description": inspect.getdoc(fn) or fn.__name__,
                "parameters": {"type": "object", "properties": props, **({"required": required} if required else {})},
            },
        }


registry = ToolRegistry()
tool = registry.register
