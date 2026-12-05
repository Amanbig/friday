"""Ties the brain, voice and hotkeys together, and survives a bad configuration."""
from __future__ import annotations

import threading

from friday import assets
from friday.core import config, errors, events, hotkey
from friday.core.brain import Brain
from friday.core.commands import is_stop
from friday.core.config import load_llm_config
from friday.core.permissions import confirmation
from friday.core.tools import registry

NO_LLM = "I don't have a language model set up yet. Right-click me and open Settings."


def greeting(address_as: str = "sir", hour: int | None = None, settings: dict | None = None) -> str:
    """What Friday says at startup, in character, e.g. "Good morning, sir. All systems online." """
    from friday.core import personality

    return personality.greeting(settings or personality.DEFAULTS, address_as, hour)


class Assistant:
    def __init__(self, mute: bool = False, listen: bool = True) -> None:
        import friday.tools  # noqa: F401  (registers built-in and generated tools)

        self.brain: Brain | None = None
        self.tts = None
        self.voice_input = None
        self._speak_replies = True
        self._voice_key = None  # (engine, voice) currently in use
        self._turn = 0           # each request gets a number; sentences from older or interrupted turns are dropped
        self._quiet_turn = -1
        self._turn_lock = threading.Lock()
        hotkey.start()

        voice = config.voice_settings()
        if mute:
            confirmation.set_speaker(lambda text: print(f"[friday asks] {text}", flush=True))
        else:
            from friday.core.voice_output import VoiceOutput

            self._voice_key = self._wanted_voice(voice)
            self.tts = VoiceOutput(*self._voice_key, device=voice["output_device"], speed=float(voice["tts_speed"]))
            confirmation.set_speaker(self.tts.say)

        if listen:
            from friday.core import voice_input

            voice_input.set_wake_words(voice["wake_words"])
            self.voice_input = voice_input.VoiceInput(
                on_command=self._on_voice_command, model_size=voice["stt_model"], language=voice["stt_language"],
                device=voice["input_device"], barge_in=bool(voice["barge_in"]))
            self.voice_input.start()

        self._speak_replies = bool(voice["speak_replies"])
        self.reload()
        events.bus.subscribe("user_text", self.submit)  # text typed into the HUD
        events.bus.subscribe("announce", self._announce)  # timers and other things Friday says unprompted
        # Interrupted ("Friday", "stop", a new typed command): don't speak the rest of the reply still streaming.
        # An answer to a yes/no question only cuts the question short; the reply after it is still spoken.
        for topic in ("hush", "stop"):
            events.bus.subscribe(topic, lambda reason=None: None if reason == "answered"
                                 else setattr(self, "_quiet_turn", self._turn))
        # Off the GUI thread: reconfiguring waits for any request that is still running.
        events.bus.subscribe("settings_saved", lambda _=None: threading.Thread(
            target=self._on_settings_saved, daemon=True, name="settings").start())
        if self.tts and self.brain and self._speak_replies:
            self.tts.say(greeting(config.voice_settings()["address_as"], settings=config.personality_settings()))
        from friday.core import mcp_client, updates

        updates.start_background_check()
        from friday.core import desktop

        desktop.tracker.start()  # remembers the window you're in, for "close this" and the like
        mcp_client.manager.apply()  # connects in the background; their tools appear when ready

    # ---- configuration ---------------------------------------------------
    def reload(self) -> bool:
        """(Re)read the config and point the brain at it. Returns False if it isn't usable."""
        try:
            llm = load_llm_config()
        except SystemExit as exc:  # missing API key or unknown provider
            errors.report("config", str(exc))
            events.bus.publish("open_settings", None)
            return False
        except Exception as exc:
            errors.report("config", exc)
            events.bus.publish("open_settings", None)
            return False
        if self.brain is None:
            self.brain = Brain(llm, registry)
        else:
            self.brain.reconfigure(llm)
        print(f"[friday] Using {llm.provider} / {llm.model} | tools={len(registry.names())}", flush=True)
        return True

    def _apply_voice_settings(self) -> None:
        from friday.core import voice_input

        voice = config.voice_settings()
        self._speak_replies = bool(voice["speak_replies"])
        voice_input.set_wake_words(voice["wake_words"])
        if self.voice_input:
            self.voice_input.reconfigure(voice["stt_model"], voice["stt_language"], voice["input_device"],
                                         bool(voice["barge_in"]))
        if self.tts:
            self.tts.configure(voice["output_device"], float(voice["tts_speed"]))
        wanted = self._wanted_voice(voice)
        if self.tts and wanted != self._voice_key:
            # Download in the background so Settings stays responsive; switch once the files are there.
            threading.Thread(target=self._switch_voice, args=wanted, daemon=True, name="voice-download").start()

    @staticmethod
    def _wanted_voice(voice: dict) -> tuple[str, str]:
        if voice["tts_engine"] == "kokoro":
            return "kokoro", voice["kokoro_voice"]
        return "piper", voice["tts_voice"]

    def _switch_voice(self, engine: str, voice: str) -> None:
        try:
            if engine == "kokoro":
                assets.ensure_kokoro()
            else:
                assets.ensure_voice(voice)
        except Exception as exc:  # offline or unknown voice: keep the current one
            errors.report("voice download", exc)
            return
        self.tts.set_voice(engine, voice)
        self._voice_key = (engine, voice)
        events.bus.publish("transcript", "New voice ready.")

    def _on_settings_saved(self) -> None:
        from friday.core import mcp_client

        hotkey.restart()
        self._apply_voice_settings()
        mcp_client.manager.apply()
        self.reload()

    def _announce(self, text: str) -> None:
        print(f"[friday] {text}", flush=True)
        if self.tts and self._speak_replies:
            self.tts.say(text)
        else:
            events.bus.publish("transcript", text)

    def shutdown(self) -> None:
        """Stop listening, talking and the hotkeys (called when Friday quits)."""
        events.bus.publish("stop", None)
        if self.voice_input:
            self.voice_input.stop()
        hotkey.stop()
        from friday.core import mcp_client

        mcp_client.manager.stop_all()
        from friday.core import desktop

        desktop.tracker.stop()

    # ---- commands ----------------------------------------------------------
    def _on_voice_command(self, command: str) -> None:
        print(f"[command] {command}", flush=True)
        self.submit(command)

    def submit(self, text: str) -> None:
        """Handle a command on a background thread (voice, HUD and terminal input)."""
        if confirmation.offer(text):  # an answer to "Okay? Say yes or no." typed instead of spoken
            events.bus.publish("transcript", text)
            return
        if is_stop(text):  # "stop" typed in the HUD works like the spoken one
            events.bus.publish("stop", None)
            events.bus.publish("transcript", "Stopped.")
            return
        if events.speaking.is_set():
            events.bus.publish("hush", None)  # a new command while Friday talks: stop talking, handle it
        threading.Thread(target=self.handle, args=(text,), daemon=True, name="command").start()

    def handle(self, text: str) -> str:
        with self._turn_lock:
            self._turn += 1
            turn = self._turn
        events.bus.publish("transcript", text)
        shown: list[str] = []

        def on_sentence(sentence: str) -> None:
            """A sentence of the reply, while the rest is still being written."""
            if turn != self._turn or turn == self._quiet_turn:
                return  # a newer request, or the user interrupted
            if self.tts and self._speak_replies:
                self.tts.say(sentence)
            else:
                shown.append(sentence)
                events.bus.publish("transcript", " ".join(shown))

        spoken = False
        try:
            if self.brain is None:
                reply = NO_LLM
                events.bus.publish("open_settings", None)
            else:
                reply = self.brain.respond(text, on_sentence=on_sentence)
                spoken = self.brain.final_spoken
        except Exception as exc:  # respond() handles its own errors; this is the last line of defence
            reply = errors.report("command", exc)
        if not events.speaking.is_set():
            events.bus.publish("state", events.IDLE)
        print(f"[friday] {reply}", flush=True)
        if turn == self._quiet_turn or turn != self._turn:
            return reply  # interrupted, or a newer request
        if not spoken:  # (otherwise it was already said sentence by sentence)
            if self.tts and self._speak_replies:
                self.tts.say(reply)
            else:
                events.bus.publish("transcript", reply)
        if reply.rstrip().endswith("?"):  # "Shall I continue?", "Which file?": the answer needs no wake word
            events.bus.publish("await_reply", None)
        return reply
