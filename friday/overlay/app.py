"""Overlay entry point."""
from __future__ import annotations

import signal
import sys
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QSurfaceFormat
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from friday.overlay.bridge import Bridge


def run() -> int:
    fmt = QSurfaceFormat()
    fmt.setAlphaBufferSize(8)
    QSurfaceFormat.setDefaultFormat(fmt)

    QQuickStyle.setStyle("Basic")  # consistent look; the native styles ignore our dark palette
    app = QGuiApplication(sys.argv)
    bridge = Bridge()
    app.aboutToQuit.connect(bridge.detach)

    # Ctrl+C / `kill`: Qt's event loop is C++ code, and Python only runs signal handlers when it gets control
    # back. A short no-op timer hands it control a few times a second, so these handlers actually run.
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: app.quit())
    tick = QTimer()
    tick.timeout.connect(lambda: None)
    tick.start(200)

    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).with_name("Hud.qml"))))
    if not engine.rootObjects():
        print("[error] the HUD failed to load (see the Qt messages above)", file=sys.stderr)
        return 1
    code = app.exec()
    # Destroy the HUD before the bridge it reads from. Otherwise Python may free the bridge first, and the
    # HUD's bindings briefly see it as null while Qt tears down ("Cannot read property ... of null").
    del engine
    del bridge
    return code
