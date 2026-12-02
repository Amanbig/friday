"""Runs ONE generated tool in an isolated subprocess.

Usage: python -I sandbox_runner.py <tool_file> <function> <describe|call>
(a packaged build runs the same code through `friday --sandbox-run ...`).
For `call`, JSON arguments are read from stdin. The last stdout line is a JSON envelope.
"""
import importlib.util
import inspect
import json
import sys

CPU_SECONDS = 30
MEMORY_BYTES = 1024 * 1024 * 1024
MAX_FILE_BYTES = 50 * 1024 * 1024


def _limit_resources() -> None:
    """CPU, memory and file-size limits. Only available on Linux/macOS; elsewhere the caller's timeout applies."""
    try:
        import resource
    except ImportError:  # Windows
        return
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE_BYTES, MAX_FILE_BYTES))
    if sys.platform.startswith("linux"):  # macOS does not enforce RLIMIT_AS
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))


def main(argv: list[str]) -> None:
    path, func_name, mode = argv[:3]
    _limit_resources()
    try:
        spec = importlib.util.spec_from_file_location("generated_tool", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        fn = getattr(module, func_name)
        if mode == "describe":
            params = [
                {
                    "name": p.name,
                    "type": getattr(p.annotation, "__name__", "str"),
                    "required": p.default is inspect.Parameter.empty,
                }
                for p in inspect.signature(fn).parameters.values()
            ]
            out = {"ok": True, "result": {"doc": inspect.getdoc(fn) or "", "params": params}}
        else:
            args = json.loads(sys.stdin.read() or "{}")
            out = {"ok": True, "result": fn(**args)}
        print("\n" + json.dumps(out, default=str))
    except BaseException as exc:  # report everything, including SystemExit
        print("\n" + json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))


if __name__ == "__main__":
    main(sys.argv[1:])
