"""`friday --selftest`: checks that every component works in this install (used by CI on packaged builds).

Needs no microphone, speakers, display or network. Set FRIDAY_SELFTEST_OUT to also write the report
to a file (windowed Windows apps have no console to print to).
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path


def run() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    lines: list[str] = []
    failures = 0

    def check(name: str, fn, required: bool = True) -> None:
        nonlocal failures
        try:
            detail = fn()
            lines.append(f"PASS  {name}" + (f"  ({detail})" if detail else ""))
        except Exception as exc:
            status = "FAIL" if required else "WARN"
            if required:
                failures += 1
            lines.append(f"{status}  {name}  ({type(exc).__name__}: {exc})")

    def version():
        from friday.cli import _version

        return _version()

    def tools():
        import friday.tools  # noqa: F401
        from friday.core.tools import registry

        count = len(registry.names())
        assert count >= 40, f"only {count} tools registered"
        return f"{count} tools"

    def config():
        from friday.core import config as cfg

        cfg.ensure_user_files()
        return cfg.read_config()["llm"]["provider"]

    def portaudio():
        try:
            import sounddevice
        except OSError as exc:  # the PortAudio library itself is missing: a broken install
            raise RuntimeError(f"PortAudio library not found: {exc}") from exc
        except Exception as exc:  # it loaded, but this machine has no working sound system (e.g. a CI runner)
            return f"library present; no sound system running here ({str(exc)[:70]})"
        return f"{len(sounddevice.query_hostapis())} audio backends"

    def whisper():
        import faster_whisper

        assets = Path(faster_whisper.__file__).parent / "assets"
        assert list(assets.glob("*.onnx")), "voice-activity model missing from the bundle"
        import numpy as np

        from friday.core.voice_input import has_voice

        # It has to actually run: listening skips transcribing whatever it says isn't speech.
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        get_speech_timestamps(np.zeros(16000, np.float32), VadOptions())
        assert not has_voice(np.random.default_rng(0).normal(0, 0.05, 32000).astype(np.float32))
        return "engine + voice detector work"

    def piper():
        import piper

        data = Path(piper.__file__).parent / "espeak-ng-data"
        assert data.is_dir(), "espeak-ng-data missing from the bundle"
        from piper import PiperVoice, SynthesisConfig  # noqa: F401

        return "engine + espeak data present"

    def kokoro():
        import espeakng_loader
        import kokoro_onnx  # noqa: F401

        assert Path(espeakng_loader.get_library_path()).exists(), "espeak-ng library missing from the bundle"
        assert Path(espeakng_loader.get_data_path()).is_dir(), "espeak-ng data missing from the bundle"
        from friday import assets

        if not assets.kokoro_installed():
            return "engine present (voice model downloads when selected)"
        from friday.core import tts_engines

        engine = tts_engines.load("kokoro", tts_engines.DEFAULT_KOKORO_VOICE)
        audio = next(engine.synth("Systems check.", 1.0))
        assert len(audio) > engine.sample_rate // 4, "Kokoro produced no audio"
        return f"synthesized {len(audio) / engine.sample_rate:.1f}s of speech"

    def onnx():
        import onnxruntime

        return ",".join(onnxruntime.get_available_providers())

    def ctranslate():
        import ctranslate2

        return ",".join(sorted(ctranslate2.get_supported_compute_types("cpu")))

    def hud():
        from PySide6.QtCore import QObject, QUrl
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuickControls2 import QQuickStyle

        from friday.overlay import bridge as bridge_module

        QQuickStyle.setStyle("Basic")
        app = QGuiApplication.instance() or QGuiApplication([])
        bridge = bridge_module.Bridge()
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("bridge", bridge)
        engine.load(QUrl.fromLocalFile(str(Path(bridge_module.__file__).with_name("Hud.qml"))))
        assert engine.rootObjects(), "Hud.qml failed to load (missing Qt QML modules?)"
        app.processEvents()
        assert engine.rootObjects()[0].findChild(QObject, "settingsWindow") is not None
        assert bridge.settingsState()["provider"]
        return "HUD and Settings load"

    def sandbox():
        from friday.tools import selfext

        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / "t.py"
            tool.write_text('def triple(n: int) -> str:\n    """Triple."""\n    return str(n * 3)\n', encoding="utf-8")
            result = selfext._run_sandbox(tool, "triple", "call", {"n": 4}, timeout=60)
        assert result == {"ok": True, "result": "12"}, result
        return "generated tools run in isolation"

    def hotkeys():
        from pynput import keyboard  # needs a display on Linux

        keyboard.HotKey.parse("<ctrl>+<shift>+<f12>")
        return "pynput ready"

    def web():
        import ddgs  # noqa: F401
        import lxml.etree  # noqa: F401
        import primp  # noqa: F401

        from friday.tools.everyday import calculate

        assert calculate("6 * 7").endswith("= 42")
        return "search libraries present"

    def mcp(kind: str):
        """The MCP client works the way users use it: Friday starts a server process and talks to it over
        stdio (kind="stdio"), or connects to one over HTTP (kind="http"). The server is this same program in its
        test-server mode."""
        import socket
        import subprocess

        from friday.core import mcp_client
        from friday.core.tools import registry

        command = _self_command("--mcp-test-server")
        http = http_log = None
        manager = mcp_client.Manager(connect_timeout=120)  # a cold start of a packaged app can be slow
        try:
            if kind == "http":
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
                    port = sock.getsockname()[1]
                http_log = tempfile.TemporaryFile()
                http = subprocess.Popen(command + ["http", str(port)], stdin=subprocess.DEVNULL,
                                        stdout=http_log, stderr=subprocess.STDOUT)
                end = time.monotonic() + 120
                while time.monotonic() < end and http.poll() is None:
                    try:
                        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                        break
                    except OSError:
                        time.sleep(0.2)
                spec = {"url": f"http://127.0.0.1:{port}/mcp"}
            else:
                spec = {"command": command[0], "args": command[1:]}
            manager.apply({"mcp": {"servers": {kind: spec}}})
            manager.wait_until_ready()
            status = manager.status()[kind]
            if status["status"] != "connected":
                if kind == "http":
                    http_log.seek(0)
                    text = " ".join(http_log.read().decode("utf-8", "replace").split())
                    extra = f" (exit code {http.poll()}; it printed: {text[-400:] or 'nothing'})"
                else:
                    extra = "; " + _stdio_probe(command)
                raise AssertionError(f"{status['error'] or status['status']}{extra}")
            result = registry.call(f"mcp_{kind}_double", {"n": 21})
            assert result == "42", result
        finally:
            manager.stop_all()
            if http is not None:
                http.terminate()
                try:
                    http.wait(10)
                except subprocess.TimeoutExpired:
                    http.kill()
            if http_log is not None:
                http_log.close()
        return f"a server over {'HTTP' if kind == 'http' else 'stdio'} answers"

    def screen():
        import mss  # noqa: F401
        from PIL import Image  # noqa: F401

        return "capture libraries present"

    check("version", version)
    check("config files", config)
    check("tools", tools)
    check("audio library (PortAudio)", portaudio)
    check("speech recognition (faster-whisper)", whisper)
    check("speech output (Piper)", piper)
    check("speech output (Kokoro)", kokoro)
    check("ONNX runtime", onnx)
    check("CTranslate2", ctranslate)
    check("HUD (Qt Quick)", hud)
    check("tool sandbox", sandbox)
    check("global hotkeys", hotkeys, required=False)   # unavailable on a headless Linux machine
    check("screen capture libraries", screen)
    check("web search and everyday tools", web)
    check("MCP client (HTTP)", lambda: mcp("http"))
    check("MCP client (stdio)", lambda: mcp("stdio"))

    report = "\n".join(lines) + f"\n{'OK' if not failures else f'{failures} FAILED'}\n"
    print(report, flush=True)
    if os.environ.get("FRIDAY_SELFTEST_OUT"):
        Path(os.environ["FRIDAY_SELFTEST_OUT"]).write_text(report, encoding="utf-8")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(run())


def _stdio_probe(command: list[str]) -> str:
    """Why a stdio server didn't answer: start it by hand (with the MCP client's minimal environment, then with
    the full one), send an MCP initialize request, and report what came back on stdout and stderr."""
    import json
    import subprocess
    import threading

    from mcp.client.stdio import get_default_environment

    request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "probe", "version": "0"}}}) + "\n"
    reports = []
    for label, env in (("minimal env", get_default_environment()), ("full env", dict(os.environ))):
        try:
            proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    env=env)
        except OSError as exc:
            reports.append(f"{label}: can't start ({exc})")
            continue
        out, err = bytearray(), bytearray()
        def pump(stream, buf) -> None:
            while True:
                chunk = stream.read1(65536)
                if not chunk:
                    return
                buf.extend(chunk)

        readers = [threading.Thread(target=pump, args=pair, daemon=True)
                   for pair in ((proc.stdout, out), (proc.stderr, err))]
        for r in readers:
            r.start()
        try:
            proc.stdin.write(request.encode())
            proc.stdin.flush()
        except OSError as exc:
            reports.append(f"{label}: stdin failed ({exc})")
        started = time.monotonic()
        deadline = started + 90
        while time.monotonic() < deadline and not out and proc.poll() is None:
            time.sleep(0.1)
        waited = time.monotonic() - started
        time.sleep(0.5)
        code = proc.poll()
        proc.kill()
        proc.wait(5)

        def show(b: bytearray) -> str:
            return " ".join(bytes(b).decode("utf-8", "replace").split())[-300:] or "nothing"

        reports.append(f"{label}: {'running' if code is None else f'exited {code}'} after {waited:.1f} s, "
                       f"stdout: {show(out)}, stderr: {show(err)}")
    return "probe: " + " / ".join(reports)


def _self_command(*args: str) -> list[str]:
    """How to run this program again: the packaged executable, or Python with the source checkout."""
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, "-m", "friday.cli", *args]


def mcp_test_server(argv: list[str]) -> int:
    """`friday --mcp-test-server [http PORT]`: a one-tool MCP server for --selftest."""
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer("friday-selftest")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))  # read-only: runs without asking
    def double(n: int) -> str:
        """Double a number."""
        return str(n * 2)

    if argv[:1] == ["http"]:
        server.run("streamable-http", host="127.0.0.1", port=int(argv[1]))
        return 0
    if sys.stdin is not None and sys.stdout is not None:
        server.run()
        return 0
    # A windowed Windows build: Python found no console streams, but the parent passed pipes. Use them directly.
    import ctypes
    import io
    import msvcrt

    import anyio
    from mcp.server.stdio import stdio_server

    kernel32 = ctypes.windll.kernel32
    raw_in = os.fdopen(msvcrt.open_osfhandle(kernel32.GetStdHandle(-10), os.O_RDONLY), "rb", buffering=0)
    raw_out = os.fdopen(msvcrt.open_osfhandle(kernel32.GetStdHandle(-11), 0), "wb", buffering=0)
    stdin = anyio.wrap_file(io.TextIOWrapper(raw_in, encoding="utf-8"))
    stdout = anyio.wrap_file(io.TextIOWrapper(raw_out, encoding="utf-8", write_through=True))
    low = server._lowlevel_server  # noqa: SLF001  (MCPServer.run() has no way to pass streams)

    async def serve() -> None:
        async with stdio_server(stdin, stdout) as (read, write):
            await low.run(read, write, low.create_initialization_options())

    anyio.run(serve)
    return 0
