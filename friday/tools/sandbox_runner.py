"""Runs ONE generated tool in an isolated subprocess.

Usage: python -I sandbox_runner.py <tool_file> <function> <describe|call> [args.json result.json]
(a packaged build runs the same code through `friday --sandbox-run ...`).
For `call`, JSON arguments come from stdin, or from args.json if given. The JSON result envelope is the
last stdout line, or is written to result.json if given (packaged GUI apps may have no usable stdio).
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
    in_path = argv[3] if len(argv) > 3 else None
    out_path = argv[4] if len(argv) > 4 else None
    _limit_resources()
    out = {"ok": False, "error": "No result."}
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
            raw = open(in_path, encoding="utf-8").read() if in_path else sys.stdin.read()
            out = {"ok": True, "result": fn(**json.loads(raw or "{}"))}
    except BaseException as exc:  # report everything, including SystemExit
        out = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    text = json.dumps(out, default=str)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print("\n" + text)


if __name__ == "__main__":
    main(sys.argv[1:])
