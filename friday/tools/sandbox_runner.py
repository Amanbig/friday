"""Runs ONE generated tool in an isolated subprocess.

Usage: python -I sandbox_runner.py <tool_file> <function> <describe|call>
For `call`, JSON arguments are read from stdin. The last stdout line is a JSON envelope.
"""
import importlib.util
import inspect
import json
import resource
import sys

CPU_SECONDS = 30
MEMORY_BYTES = 1024 * 1024 * 1024
MAX_FILE_BYTES = 50 * 1024 * 1024


def main() -> None:
    path, func_name, mode = sys.argv[1:4]
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE_BYTES, MAX_FILE_BYTES))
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


main()
