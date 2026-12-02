"""Text-to-speech with Piper. Speaks queued text sentence by sentence."""
from __future__ import annotations

import queue
import re
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

from friday.core import audio as audio_devices, errors, events, paths

DEFAULT_MODEL = paths.models_dir() / "piper" / "en_GB-jenny_dioco-medium.onnx"
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_TAIL_S = 0.4  # keep the mic muted briefly after playback to skip echo


class VoiceOutput:
    def __init__(self, model_path: Path | str = DEFAULT_MODEL, device: str = "", speed: float = 1.0) -> None:
        self.model_path = str(model_path)
        self.device = device  # device name from Settings; empty = system default
        self.speed = speed
        self._voice = None
        self._queue: "queue.Queue[str | None]" = queue.Queue()
        self._interrupt = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="voice-output")
        self._thread.start()
        events.bus.subscribe("stop", lambda _=None: self.stop())

    def configure(self, device: str, speed: float) -> None:
        """Change speaker and speech speed. Takes effect from the next sentence."""
        self.device = device
        self.speed = speed

    def set_voice(self, model_path: Path | str) -> None:
        """Use a different voice from the next sentence on."""
        self.model_path = str(model_path)
        self._voice = None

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
        from piper import PiperVoice

        if self._voice is None:
            if not Path(self.model_path).exists():
                # First run (or a packaged install): fetch the voice instead of failing.
                from friday import assets

                events.bus.publish("transcript", "Downloading my voice (first run only)...")
                assets.ensure_voice(Path(self.model_path).stem)
            self._voice = PiperVoice.load(self.model_path)
        return self._voice

    def _run(self) -> None:
        while True:
            text = self._queue.get()
            if text is None:
                return
            self._interrupt.clear()
            events.speaking.set()
            events.bus.publish("state", events.SPEAKING)
            events.bus.publish("transcript", text)
            try:
                self._speak(text)
            except Exception as exc:  # audio device errors must not kill the thread
                errors.report("speech output", exc)
            finally:
                events.bus.publish("level", 0.0)
                if self._queue.empty():
                    time.sleep(_TAIL_S)
                    events.speaking.clear()
                    events.bus.publish("state", events.IDLE)

    def _speak(self, text: str) -> None:
        from piper import SynthesisConfig

        voice = self._load()
        with sd.OutputStream(
            samplerate=voice.config.sample_rate, channels=1, dtype="int16",
            device=audio_devices.resolve(self.device, "output"),
        ) as out:
            for sentence in _SENTENCE_RE.split(text):
                if not sentence.strip():
                    continue
                for chunk in voice.synthesize(sentence, syn_config=SynthesisConfig(length_scale=1.0 / self.speed)):
                    audio = chunk.audio_int16_array
                    for i in range(0, len(audio), 1024):
                        if self._interrupt.is_set():
                            return
                        block = audio[i : i + 1024]
                        rms = float(np.sqrt(np.mean((block / 32768.0) ** 2)))
                        events.bus.publish("level", min(1.0, rms * 5))
                        out.write(block.reshape(-1, 1))
