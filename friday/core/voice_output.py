"""Text-to-speech output. Speaks queued text sentence by sentence with the chosen engine (Piper or Kokoro)."""
from __future__ import annotations

import queue
import re
import threading
import time

import numpy as np

from friday import assets
from friday.core import audio as audio_devices, errors, events, tts_engines

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_TAIL_S = 0.4  # keep the mic muted briefly after playback to skip echo
BLOCK = 1024
STALL_S = 4.0  # an audio write normally takes well under a second; longer means the device has stalled


class VoiceOutput:
    def __init__(self, engine: str = "piper", voice: str = assets.DEFAULT_VOICE, device: str = "",
                 speed: float = 1.0) -> None:
        self.engine_name = engine
        self.voice = voice
        self.device = device  # device name from Settings; empty = system default
        self.speed = speed
        self._engine = None
        self._lock = threading.Lock()  # guards engine switching
        self._queue: "queue.Queue[str | None]" = queue.Queue()
        self._interrupt = threading.Event()
        self._generation = 0              # bumped when a stalled worker is abandoned
        self._busy_since: float | None = None  # when the current device call (open/write) started
        self._stream = None
        self._start_worker()
        threading.Thread(target=self._watchdog, daemon=True, name="voice-output-watchdog").start()
        events.bus.subscribe("stop", lambda _=None: self.stop())
        # "hush" only stops the talking (the user interrupted or answered); "stop" also cancels the task.
        events.bus.subscribe("hush", lambda _=None: self.stop())

    def _start_worker(self) -> None:
        self._generation += 1
        gen = self._generation
        self._thread = threading.Thread(target=self._run, args=(gen,), daemon=True, name=f"voice-output-{gen}")
        self._thread.start()

    def _watchdog(self) -> None:
        """If the speaker stops accepting audio, free the mic and the HUD and carry on with a fresh worker."""
        while True:
            time.sleep(0.5)
            since = self._busy_since
            if since is None or time.monotonic() - since < STALL_S:
                continue
            self._busy_since = None
            stream, self._stream = self._stream, None
            if stream is not None:  # aborting can itself block on a broken device, so do it off this thread
                threading.Thread(target=lambda: _quiet_abort(stream), daemon=True).start()
            self._start_worker()   # the stuck worker exits by itself if the device ever comes back
            events.speaking.clear()
            events.bus.publish("level", 0.0)
            events.bus.publish("state", events.IDLE)
            errors.report("speech output", "The speaker isn't responding, so I stopped talking. "
                                           "Check the output device in Settings > Voice.")

    def configure(self, device: str, speed: float) -> None:
        """Change speaker and speech speed. Takes effect from the next sentence."""
        self.device = device
        self.speed = speed

    def set_voice(self, engine: str, voice: str) -> None:
        """Use a different engine or voice from the next reply on (it loads, and downloads if needed, then)."""
        with self._lock:
            if (engine, voice) != (self.engine_name, self.voice):
                self.engine_name, self.voice, self._engine = engine, voice, None

    def say(self, text: str) -> None:
        """Queue text to be spoken. Returns immediately."""
        text = text.strip()
        if text:
            self._queue.put(text)

    def stop(self) -> None:
        """Cut off current speech and drop anything queued."""
        self._interrupt.set()
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def _load(self):
        with self._lock:
            if self._engine is not None:
                return self._engine
            engine, voice = self.engine_name, self.voice
        try:
            loaded = tts_engines.load(engine, voice)
        except Exception as exc:
            if engine == "piper":
                raise
            # Kokoro unavailable (offline on first use, corrupted download...): keep talking with Piper.
            errors.report("speech output", exc)
            events.bus.publish("error", {"message": "Kokoro isn't available right now, so I'm using the Piper voice."})
            loaded = tts_engines.load("piper", assets.DEFAULT_VOICE)
        with self._lock:
            if (engine, voice) == (self.engine_name, self.voice):  # not switched again meanwhile
                self._engine = loaded
        return loaded

    def _run(self, gen: int) -> None:
        while gen == self._generation:
            try:
                text = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if text is None:
                return
            if gen != self._generation:  # abandoned while waiting: hand the text to the new worker
                self._queue.put(text)
                return
            self._interrupt.clear()
            events.bus.publish("speech_text", text)  # voice input uses it to ignore Friday's own voice
            events.speaking.set()
            events.bus.publish("state", events.SPEAKING)
            events.bus.publish("transcript", text)
            try:
                self._speak(text)
            except Exception as exc:  # audio device errors must not kill the thread
                errors.report("speech output", exc)
            finally:
                self._busy_since = None
                if gen != self._generation:  # the watchdog already cleaned up after us
                    return
                events.bus.publish("level", 0.0)
                if self._queue.empty():
                    time.sleep(_TAIL_S)
                    events.speaking.clear()
                    events.bus.publish("state", events.IDLE)

    def _speak(self, text: str) -> None:
        engine = self._load()
        events.bus.publish("transcript", text)  # replaces any download progress shown while loading
        self._busy_since = time.monotonic()
        with _sounddevice().OutputStream(
            samplerate=engine.sample_rate, channels=1, dtype="int16",
            device=audio_devices.resolve(self.device, "output"),
        ) as out:
            self._stream = out
            self._busy_since = None
            for sentence in _SENTENCE_RE.split(text):
                if not sentence.strip():
                    continue
                for audio in engine.synth(sentence, self.speed):
                    for i in range(0, len(audio), BLOCK):
                        if self._interrupt.is_set():
                            return
                        block = audio[i : i + BLOCK]
                        rms = float(np.sqrt(np.mean((block / 32768.0) ** 2)))
                        events.bus.publish("level", min(1.0, rms * 5))
                        self._busy_since = time.monotonic()
                        out.write(block.reshape(-1, 1))
                        self._busy_since = None
            self._stream = None


def _quiet_abort(stream) -> None:
    try:
        stream.abort(ignore_errors=True)
    except Exception:
        pass


def _sounddevice():
    """The audio library, loaded on first use. Loading it starts PortAudio, which fails on a machine without a
    working sound system; importing it at the top would stop Friday from starting at all. Here the failure
    becomes an error in the HUD, and typing still works."""
    import sounddevice

    return sounddevice
