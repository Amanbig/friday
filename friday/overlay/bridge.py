"""Bridge between the core event bus and QML."""
from __future__ import annotations

from PySide6.QtCore import QObject, Property, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QFontDatabase

from friday.core import config, events, paths, settings


class Bridge(QObject):
    stateChanged = Signal()
    levelChanged = Signal()
    transcriptChanged = Signal()
    errorChanged = Signal()
    usageSummaryChanged = Signal()
    openSettingsRequested = Signal()
    textBarModeChanged = Signal()
    hudStyleChanged = Signal()
    hudLabelChanged = Signal()
    toggleTextBarRequested = Signal()
    modelsFetched = Signal(str, list, list, str)  # provider, chat models, vision models, error ('' if fine)
    # Bus callbacks may run on non-GUI threads; queued signals hop to the GUI thread.
    _stateIn = Signal(str)
    _levelIn = Signal(float)
    _transcriptIn = Signal(str)
    _errorIn = Signal(str)
    _usageIn = Signal(str)
    _openSettingsIn = Signal()
    _toggleBarIn = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._state = events.IDLE
        self._level = 0.0
        self._transcript = ""
        self._error = ""
        self._usage_summary = ""
        self._text_bar_mode = self._read_text_bar_mode()
        self._hud_style = self._read_hud_style()
        self._assistant_name, self._show_name, self._show_state, self._show_usage, self._show_transcript = self._read_hud_label()
        self._stateIn.connect(self._setState)
        self._levelIn.connect(self._setLevel)
        self._transcriptIn.connect(self._setTranscript)
        self._errorIn.connect(self._setError)
        self._usageIn.connect(self._setUsageSummary)
        self._openSettingsIn.connect(self.openSettingsRequested)
        self._toggleBarIn.connect(self.toggleTextBarRequested)
        self._subscriptions = [
            ("state", self._stateIn.emit),
            ("level", lambda v: self._levelIn.emit(float(v))),
            ("transcript", self._transcriptIn.emit),
            ("error", lambda p: self._errorIn.emit(str(p.get("message", p)) if isinstance(p, dict) else str(p))),
            ("usage", lambda snap: self._usageIn.emit(self._format_usage(snap))),
            ("open_settings", lambda _=None: self._openSettingsIn.emit()),
            ("toggle_text_bar", lambda _=None: self._toggleBarIn.emit()),
        ]
        for topic, handler in self._subscriptions:
            events.bus.subscribe(topic, handler)

    def detach(self) -> None:
        """Stop receiving events. Called before Qt destroys this object, so background threads that are
        still talking (voice input, speech) don't hit a deleted Qt object while Friday quits."""
        for topic, handler in self._subscriptions:
            events.bus.unsubscribe(topic, handler)
        self._subscriptions = []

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

    @Slot(str)
    def _setUsageSummary(self, value: str) -> None:
        self._usage_summary = value
        self.usageSummaryChanged.emit()

    @staticmethod
    def _format_usage(snap) -> str:
        if not isinstance(snap, dict):
            return ""
        parts = []
        if snap.get("total_tokens"):
            tok = f"{snap['total_tokens']} tok"
            if snap.get("cached_tokens"):
                tok += f" ({snap.get('cache_hit_pct', 0):.0f}% cached)"
            parts.append(tok)
        if snap.get("avg_tools_available"):
            parts.append(f"{snap.get('avg_tools_sent', 0):g}/{snap['avg_tools_available']:g} tools")
        if snap.get("a11y_hits"):
            parts.append(f"a11y {snap['a11y_hits']}")
        if snap.get("vision_skipped"):
            parts.append(f"{snap['vision_skipped']} vis skip")
        if snap.get("escalations"):
            parts.append("escalated")
        elif snap.get("fast_calls") and not snap.get("strong_calls"):
            parts.append("fast")
        return "  ·  ".join(parts)

    @Property(str, notify=usageSummaryChanged)
    def usageSummary(self) -> str:
        return self._usage_summary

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

    @Property(str, constant=True)
    def about(self) -> str:
        """Version and licence notice for the Settings footer."""
        from friday.cli import _version

        return f"Friday {_version()}  ·  GNU GPL v3 or later, no warranty  ·  source: github.com/Amanbig/friday"

    @Property(str, constant=True)
    def monoFont(self) -> str:
        """The system's fixed-width font (differs per OS: DejaVu Sans Mono, Consolas, Menlo...)."""
        return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()

    @staticmethod
    def _read_text_bar_mode() -> str:
        try:
            mode = config.ui_settings()["text_bar"]
        except Exception:
            mode = "always"
        return mode if mode in config.TEXT_BAR_MODES else "always"

    @staticmethod
    def _read_hud_style() -> str:
        try:
            style = config.ui_settings()["hud_style"]
        except Exception:
            style = "reactor"
        return style if style in config.HUD_STYLES else "reactor"

    @staticmethod
    def _read_hud_label() -> tuple[str, bool, bool, bool, bool]:
        try:
            ui = config.ui_settings()
        except Exception:
            ui = config.UI_DEFAULTS
        name = str(ui.get("assistant_name", "F.R.I.D.A.Y")).strip() or "F.R.I.D.A.Y"
        return (
            name,
            bool(ui.get("show_name", True)),
            bool(ui.get("show_state", True)),
            bool(ui.get("show_usage", True)),
            bool(ui.get("show_transcript", True)),
        )

    @Property(str, notify=textBarModeChanged)
    def textBarMode(self) -> str:
        return self._text_bar_mode

    @Property(str, notify=hudStyleChanged)
    def hudStyle(self) -> str:
        return self._hud_style

    @Property(str, notify=hudLabelChanged)
    def assistantName(self) -> str:
        return self._assistant_name

    @Property(bool, notify=hudLabelChanged)
    def showName(self) -> bool:
        return self._show_name

    @Property(bool, notify=hudLabelChanged)
    def showState(self) -> bool:
        return self._show_state

    @Property(bool, notify=hudLabelChanged)
    def showUsage(self) -> bool:
        return self._show_usage

    @Property(bool, notify=hudLabelChanged)
    def showTranscript(self) -> bool:
        return self._show_transcript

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

    @Slot(result="QVariant")
    def settingsState(self) -> dict:
        return settings.get_state()

    @Slot("QVariant", result="QVariant")
    def saveSettings(self, values) -> dict:
        try:
            if hasattr(values, "toVariant"):  # a JS object from QML arrives as a QJSValue
                values = values.toVariant()
            ok, message = settings.save(dict(values))
        except Exception as exc:  # e.g. disk full or unreadable config; show it instead of failing silently
            from friday.core import errors

            ok, message = False, errors.report("settings", exc, show=False)
        if ok:
            mode = self._read_text_bar_mode()
            if mode != self._text_bar_mode:
                self._text_bar_mode = mode
                self.textBarModeChanged.emit()
            style = self._read_hud_style()
            if style != self._hud_style:
                self._hud_style = style
                self.hudStyleChanged.emit()
            label_cfg = self._read_hud_label()
            if label_cfg != (self._assistant_name, self._show_name, self._show_state, self._show_usage, self._show_transcript):
                (self._assistant_name, self._show_name, self._show_state,
                 self._show_usage, self._show_transcript) = label_cfg
                self.hudLabelChanged.emit()
            events.bus.publish("settings_saved", None)
        return {"ok": ok, "message": message}

    @Slot(str, str, bool)
    def fetchModels(self, provider: str, api_key: str, force: bool = False) -> None:
        """Ask the provider for its models in the background; the answer arrives as modelsFetched."""
        import threading

        def work() -> None:
            try:
                found, error = settings.list_models(provider, api_key, force), ""
            except Exception as exc:
                from friday.core import errors

                found = {"models": [], "vision": []}
                error = str(exc) if isinstance(exc, ValueError) else errors.describe(exc)
            self.modelsFetched.emit(provider, found["models"], found["vision"], error)  # queued to the GUI thread

        threading.Thread(target=work, daemon=True, name="list-models").start()

    @Slot(result="QVariant")
    def mcpStatus(self) -> list:
        """How each MCP server is doing (polled while Settings > MCP is open)."""
        from friday.core import settings as settings_module

        try:
            return settings_module.mcp_state()
        except Exception:
            return []

    @Slot(str, str, result=str)
    def previewGreeting(self, preset: str, address_as: str) -> str:
        from friday.core import personality

        return personality.greeting({"preset": preset}, address_as)

    @Slot()
    def openConfigFolder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.config_dir())))

    @Slot()
    def stop(self) -> None:
        events.bus.publish("stop", None)

    @Slot()
    def quit(self) -> None:
        from PySide6.QtGui import QGuiApplication

        QGuiApplication.quit()
