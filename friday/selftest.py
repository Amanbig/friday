"""`friday --selftest`: checks that every component works in this install (used by CI on packaged builds).

Needs no microphone, speakers, display or network. Set FRIDAY_SELFTEST_OUT to also write the report
to a file (windowed Windows apps have no console to print to).
"""
from __future__ import annotations

import os
import sys
import tempfile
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
        return "engine + assets present"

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

    def mcp():
        """The MCP SDK is bundled and works: list and call a tool on a server inside this process."""
        import asyncio

        from mcp import Client
        from mcp.client.stdio import stdio_client  # noqa: F401  (the transports Friday uses)
        from mcp.client.streamable_http import streamable_http_client  # noqa: F401
        from mcp.server.mcpserver import MCPServer

        server = MCPServer("selftest")

        @server.tool()
        def double(n: int) -> str:
            """Double."""
            return str(n * 2)

        async def go() -> str:
            async with Client(server) as client:
                assert [t.name for t in (await client.list_tools()).tools] == ["double"]
                return (await client.call_tool("double", {"n": 21})).content[0].text

        assert asyncio.run(go()) == "42"
        return "client and transports present"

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
    check("MCP client", mcp)

    report = "\n".join(lines) + f"\n{'OK' if not failures else f'{failures} FAILED'}\n"
    print(report, flush=True)
    if os.environ.get("FRIDAY_SELFTEST_OUT"):
        Path(os.environ["FRIDAY_SELFTEST_OUT"]).write_text(report, encoding="utf-8")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(run())
