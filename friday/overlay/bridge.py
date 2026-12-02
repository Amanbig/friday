"""Bridge between the core event bus and QML."""
from __future__ import annotations

from PySide6.QtCore import QObject, Property, Signal, Slot

from friday.core import events


class Bridge(QObject):
    stateChanged = Signal()
    levelChanged = Signal()
    transcriptChanged = Signal()
    errorChanged = Signal()
    openSettingsRequested = Signal()
    # Bus callbacks may run on non-GUI threads; queued signals hop to the GUI thread.
    _stateIn = Signal(str)
    _levelIn = Signal(float)
    _transcriptIn = Signal(str)
    _errorIn = Signal(str)
    _openSettingsIn = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._state = events.IDLE
        self._level = 0.0
        self._transcript = ""
        self._error = ""
        self._stateIn.connect(self._setState)
        self._levelIn.connect(self._setLevel)
        self._transcriptIn.connect(self._setTranscript)
        self._errorIn.connect(self._setError)
        self._openSettingsIn.connect(self.openSettingsRequested)
        events.bus.subscribe("state", self._stateIn.emit)
        events.bus.subscribe("level", lambda v: self._levelIn.emit(float(v)))
        events.bus.subscribe("transcript", self._transcriptIn.emit)
        events.bus.subscribe("error", lambda p: self._errorIn.emit(str(p.get("message", p)) if isinstance(p, dict) else str(p)))
        events.bus.subscribe("open_settings", lambda _=None: self._openSettingsIn.emit())

    @Slot(str)
    def _setState(self, value: str) -> None:
        self._state = value
        self.stateChanged.emit()

    @Slot(float)
    def _setLevel(self, value: float) -> None:
        self._level = max(0.0, min(1.0, value))
        self.levelChanged.emit()

    @Slot(str)
    def _setTranscript(self, value: str) -> None:
        self._transcript = value
        self.transcriptChanged.emit()

    @Slot(str)
    def _setError(self, value: str) -> None:
        self._error = value
        self.errorChanged.emit()

    @Property(str, notify=stateChanged)
    def state(self) -> str:
        return self._state

    @Property(float, notify=levelChanged)
    def level(self) -> float:
        return self._level

    @Property(str, notify=transcriptChanged)
    def transcript(self) -> str:
        return self._transcript

    @Property(str, notify=errorChanged)
    def error(self) -> str:
        return self._error

    @Slot()
    def clearError(self) -> None:
        self._setError("")

    @Slot(str)
    def submit(self, text: str) -> None:
        """Text typed into the HUD. Handled the same way as a spoken command."""
        text = text.strip()
        if text:
            self._setError("")
            events.bus.publish("user_text", text)

    @Slot()
    def stop(self) -> None:
        events.bus.publish("stop", None)

    @Slot()
    def quit(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.quit()
