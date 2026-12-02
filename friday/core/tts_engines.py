"""Text-to-speech engines behind one interface: Piper (fast, small) and Kokoro (more natural, larger).

An engine has a `sample_rate` and `synth(sentence, speed)`, which yields int16 audio blocks.
"""
from __future__ import annotations

from typing import Iterator

import numpy as np

from friday import assets

ENGINES = ("piper", "kokoro")

# English Kokoro voices (af/am = American female/male, bf/bm = British female/male). Other languages need
# extra phonemizer data, so they are not offered.
KOKORO_VOICES = [
    "bf_emma", "bf_isabella", "bf_alice", "bf_lily",
    "af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky", "af_nova", "af_river", "af_jessica", "af_kore",
    "af_aoede", "af_alloy",
    "bm_george", "bm_lewis", "bm_daniel", "bm_fable",
    "am_michael", "am_adam", "am_eric", "am_liam", "am_onyx", "am_echo", "am_fenrir", "am_puck",
]
DEFAULT_KOKORO_VOICE = "bf_emma"


class PiperEngine:
    def __init__(self, voice_id: str) -> None:
        from piper import PiperVoice

        assets.ensure_voice(voice_id)
        self._voice = PiperVoice.load(str(assets.voice_path(voice_id)))
        self.sample_rate = self._voice.config.sample_rate

    def synth(self, sentence: str, speed: float) -> Iterator[np.ndarray]:
        from piper import SynthesisConfig

        for chunk in self._voice.synthesize(sentence, syn_config=SynthesisConfig(length_scale=1.0 / speed)):
            yield chunk.audio_int16_array


class KokoroEngine:
    sample_rate = 24000

    def __init__(self, voice: str) -> None:
        from kokoro_onnx import Kokoro

        if voice not in KOKORO_VOICES:
            raise ValueError(f"Unknown Kokoro voice '{voice}'.")
        model, voices = assets.ensure_kokoro()
        self._kokoro = Kokoro(str(model), str(voices))
        self._voice = voice
        self._lang = "en-gb" if voice.startswith("b") else "en-us"

    def synth(self, sentence: str, speed: float) -> Iterator[np.ndarray]:
        samples, rate = self._kokoro.create(sentence, voice=self._voice, speed=speed, lang=self._lang)
        if rate != self.sample_rate:  # not expected, but never play at the wrong pitch
            self.sample_rate = rate
        yield (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)


def load(engine: str, voice: str):
    if engine == "kokoro":
        return KokoroEngine(voice)
    return PiperEngine(voice)
