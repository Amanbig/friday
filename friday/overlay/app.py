"""Overlay entry point."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtGui import QGuiApplication

from friday.overlay.bridge import Bridge


def run() -> int:
    fmt = QSurfaceFormat()
    fmt.setAlphaBufferSize(8)
    QSurfaceFormat.setDefaultFormat(fmt)

    QQuickStyle.setStyle("Basic")  # consistent look; the native styles ignore our dark palette
    app = QGuiApplication(sys.argv)
    bridge = Bridge()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).with_name("Hud.qml"))))
    if not engine.rootObjects():
        print("[error] the HUD failed to load (see the Qt messages above)", file=sys.stderr)
        return 1
    return app.exec()
