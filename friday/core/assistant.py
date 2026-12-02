"""Ties the brain, speech output and hotkey together, and survives a bad configuration."""
from __future__ import annotations

import threading

from friday.core import errors, events, hotkey
from friday.core.brain import Brain
from friday.core.commands import is_stop
from friday.core.config import load_llm_config
from friday.core.permissions import confirmation
from friday.core.tools import registry

NO_LLM = "I don't have a language model set up yet. Right-click me and open Settings."


class Assistant:
    def __init__(self, mute: bool = False) -> None:
        import friday.tools  # noqa: F401  (registers built-in and generated tools)

        self.brain: Brain | None = None
        self.tts = None
        hotkey.start()

        if mute:
            confirmation.set_speaker(lambda text: print(f"[friday asks] {text}", flush=True))
        else:
            from friday.core.voice_output import VoiceOutput

            self.tts = VoiceOutput()
            confirmation.set_speaker(self.tts.say)

        self.reload()
        events.bus.subscribe("user_text", self.submit)  # text typed into the HUD
        # Off the GUI thread: reconfiguring waits for any request that is still running.
        events.bus.subscribe("settings_saved", lambda _=None: threading.Thread(
            target=self._on_settings_saved, daemon=True, name="settings").start())
        if self.tts and self.brain:
            self.tts.say("Friday online.")

    def reload(self) -> bool:
        """(Re)read the config and point the brain at it. Returns False if it isn't usable."""
        try:
            config = load_llm_config()
        except SystemExit as exc:  # missing API key or unknown provider
            errors.report("config", str(exc))
            events.bus.publish("open_settings", None)
            return False
        except Exception as exc:
            errors.report("config", exc)
            events.bus.publish("open_settings", None)
            return False
        if self.brain is None:
            self.brain = Brain(config, registry)
        else:
            self.brain.reconfigure(config)
        message = f"Using {config.provider} / {config.model}"
        print(f"[friday] {message} | tools={len(registry.names())}", flush=True)
        events.bus.publish("transcript", message)
        return True

    def _on_settings_saved(self) -> None:
        hotkey.restart()
        if self.reload() and self.tts:
            self.tts.say("Settings applied.")

    def submit(self, text: str) -> None:
        """Handle a command on a background thread (voice and HUD input)."""
        if is_stop(text):  # "stop" typed in the HUD works like the spoken one
            events.bus.publish("stop", None)
            events.bus.publish("transcript", "Stopped.")
            return
        threading.Thread(target=self.handle, args=(text,), daemon=True, name="command").start()

    def handle(self, text: str) -> str:
        events.bus.publish("transcript", text)
        try:
            if self.brain is None:
                reply = NO_LLM
                events.bus.publish("open_settings", None)
            else:
                reply = self.brain.respond(text)
        except Exception as exc:  # respond() handles its own errors; this is the last line of defence
            reply = errors.report("command", exc)
        events.bus.publish("state", events.IDLE)
        print(f"[friday] {reply}", flush=True)
        if self.tts:
            self.tts.say(reply)
        else:
            events.bus.publish("transcript", reply)
        return reply
