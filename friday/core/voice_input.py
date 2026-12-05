"""Microphone capture, endpointing, wake word and speech-to-text.

Flow: mic -> split into utterances by silence -> Whisper -> if the text contains
the wake word, treat what follows as a command (or wait for the next utterance).
"""
from __future__ import annotations

import queue
import re
import threading
import time
from typing import Callable

import numpy as np

from friday.core import audio as audio_devices, errors, events
from friday.core.commands import is_stop
from friday.core.permissions import confirmation

SAMPLE_RATE = 16000
BLOCK = 480  # 30 ms
MIN_SPEECH_S = 0.3
END_SILENCE_S = 0.7
MAX_UTTERANCE_S = 15
FOLLOWUP_WINDOW_S = 6  # after wake word alone, how long we wait for the command
REPLY_WINDOW_S = 8     # after Friday asks a question, how long an answer needs no wake word
MIN_VOICE_S = 0.25     # an utterance with less speech than this in it (a clap, music, the fan) is not transcribed
MIC_SILENT_S = 5.0     # an open mic delivers a block every 30 ms; nothing for this long means it's stuck
# While Friday talks the mic still listens, but only for her name, "stop", or a yes/no answer.
BARGE_FACTOR = 2.5         # how much louder than her own voice in the mic you need to be
MAX_BARGE_UTTERANCE_S = 4  # her name or "stop" is short; longer is probably her own voice
SPOKEN_MEMORY_S = 20       # how long what she said is remembered for recognising her own echo
_ANSWER_WORDS = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "no", "nope", "nah", "cancel", "confirm"}
_WORD = re.compile(r"[a-z']+")

DEFAULT_WAKE_WORDS = ["friday", "fry day", "fri day"]


def build_wake_re(words: list[str]) -> re.Pattern:
    """Regex matching any wake word (spaces may be any whitespace), optionally followed by 's."""
    cleaned = [w.strip() for w in words if w.strip()] or DEFAULT_WAKE_WORDS
    alternatives = "|".join(r"\s+".join(re.escape(part) for part in w.split()) for w in cleaned)
    return re.compile(rf"\b(?:{alternatives})(?:'s)?\b[,.!?\s]*", re.IGNORECASE)


WAKE_RE = build_wake_re(DEFAULT_WAKE_WORDS)


def set_wake_words(words: list[str]) -> None:
    global WAKE_RE
    WAKE_RE = build_wake_re(words)


def extract_command(text: str) -> tuple[bool, str]:
    """Return (wake_word_heard, command_text_after_it)."""
    m = WAKE_RE.search(text)
    # Only accept the wake word at the start ("Hey Friday, ..."), not mid-sentence.
    if not m or len(text[: m.start()].split()) > 1:
        return False, ""
    return True, text[m.end():].strip(" ,.!?")


class VoiceInput:
    def __init__(
        self,
        on_command: Callable[[str], None],
        model_size: str = "base.en",
        device: str = "",  # device name from Settings; empty = system default
        language: str = "en",
        barge_in: bool = True,
    ) -> None:
        self.on_command = on_command
        self.model_size = model_size
        self.language = language
        self.device = device
        self._audio: "queue.Queue[np.ndarray]" = queue.Queue()
        self._stop = threading.Event()
        self.barge_in = barge_in
        self._spoken: list[tuple[float, str]] = []  # (time, text) Friday said recently
        self._echo_level = 0.0                     # how loud her own voice is in the mic
        self._awaiting_command_until = 0.0
        events.bus.subscribe("speech_text", self._remember_spoken)
        events.bus.subscribe("await_reply", self._await_reply)  # Friday asked something: answer without her name
        self._restart = threading.Event()  # set to reopen the mic (e.g. after changing the device)
        self._thread: threading.Thread | None = None
        self._model = None
        self._last_audio = time.monotonic()

    # ---- lifecycle -------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(
            target=errors.guarded_loop, args=("voice input", self._run, self._stop), daemon=True, name="voice-input")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # ---- internals -------------------------------------------------------
    def _load_model(self):
        from faster_whisper import WhisperModel

        if self._model is None:
            from friday import assets

            if not assets.whisper_cached(self.model_size):
                events.bus.publish("transcript", "Downloading the speech model (first run only)...")
            self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
        return self._model

    def _callback(self, indata, frames, time_info, status) -> None:
        self._audio.put(indata[:, 0].copy())

    def reconfigure(self, model_size: str, language: str, device: str | None = None,
                    barge_in: bool | None = None) -> None:
        """Switch speech model, language or microphone. A new model loads on the next utterance."""
        if barge_in is not None:
            self.barge_in = barge_in
        if device is not None and device != self.device:
            self.device = device
            self._restart.set()
        if model_size != self.model_size:
            self.model_size = model_size
            self._model = None
        self.language = language

    def _transcribe(self, audio: np.ndarray) -> str:
        if self._model is None:
            events.bus.publish("transcript", "Loading speech model...")
        segments, _ = self._load_model().transcribe(
            audio, language=None if self.language == "auto" else self.language, beam_size=1, vad_filter=False,
            condition_on_previous_text=False,
        )
        return " ".join(s.text.strip() for s in segments).strip()

    def _next_block(self) -> np.ndarray | None:
        """The next 30 ms of audio, or None after a short wait. Raises if the mic has gone silent."""
        try:
            block = self._audio.get(timeout=0.2)
        except queue.Empty:
            if time.monotonic() - self._last_audio > MIC_SILENT_S:
                # Raising makes guarded_loop report it and reopen the microphone after a pause.
                raise errors.UserFacingError(
                    "The microphone isn't sending any audio. I'll keep retrying. Check it in Settings > Listening.")
            return None
        self._last_audio = time.monotonic()
        return block

    def _calibrate(self, seconds: float = 1.0) -> float:
        """Measure ambient noise and return a speech threshold."""
        levels = []
        end = time.time() + seconds
        while time.time() < end and not self._stop.is_set():
            block = self._next_block()
            if block is not None:
                levels.append(float(np.sqrt(np.mean(block ** 2))))
        return max(0.01, float(np.percentile(levels, 90)) * 3) if levels else 0.01

    def _run(self) -> None:
        """Run listening sessions until stopped. A session ends early when the mic changes."""
        while not self._stop.is_set():
            self._restart.clear()
            self._session()

    def _session(self) -> None:
        events.bus.publish("transcript", "Loading speech model...")
        self._load_model()
        while not self._audio.empty():  # drop audio from a previous device
            self._audio.get_nowait()
        self._last_audio = time.monotonic()
        with _sounddevice().InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32",
            blocksize=BLOCK, device=audio_devices.resolve(self.device, "input"), callback=self._callback,
        ):
            threshold = self._calibrate()
            events.bus.publish("transcript", 'Say "Friday" to wake me.')
            events.bus.publish("state", events.IDLE)
            self._awaiting_command_until = 0.0

            while not self._stop.is_set() and not self._restart.is_set():
                captured = self._record_utterance(threshold)
                if captured is None:
                    continue
                utterance, during_speech = captured
                if not during_speech and not has_voice(utterance):
                    continue  # loud, but not speech: skip the (much slower) transcription
                if not during_speech:
                    events.bus.publish("state", events.THINKING)
                text = self._transcribe(utterance)
                if text:
                    self._handle(text, during_speech)
                elif not during_speech:
                    events.bus.publish("state", events.IDLE)

    # ---- what to do with what was heard --------------------------------------
    def _handle(self, text: str, during_speech: bool = False) -> None:
        if during_speech:
            self._handle_interruption(text)
            return
        if is_stop(text):
            events.bus.publish("stop", None)
            events.bus.publish("transcript", "Stopped.")
            events.bus.publish("state", events.IDLE)
            return
        if confirmation.offer(text):  # answer to a yes/no question, no wake word needed
            events.bus.publish("state", events.IDLE)
            return
        heard, command = extract_command(text)
        in_followup = time.time() < self._awaiting_command_until
        if heard and command:
            self._dispatch(command)
            self._awaiting_command_until = 0.0
        elif heard:
            self._ask_for_command()
        elif in_followup and not self.is_echo(text):
            self._dispatch(text)
            self._awaiting_command_until = 0.0
        else:
            events.bus.publish("state", events.IDLE)

    def _handle_interruption(self, text: str) -> None:
        """Heard while Friday was talking: only her name, "stop" or a yes/no answer count; the rest is ignored."""
        if self.is_echo(text):
            return
        if is_stop(text):
            events.bus.publish("stop", None)  # stops talking and the task
            events.bus.publish("transcript", "Stopped.")
            return
        if confirmation.pending and confirmation.offer(text):  # offer() also stops the question
            return
        heard, command = extract_command(text)
        if not heard:
            return  # people talking in the room, the TV...: not for Friday
        events.bus.publish("hush", None)  # stop talking, keep the task
        if command:
            self._dispatch(command)
        else:
            self._ask_for_command()

    def _await_reply(self, _payload=None) -> None:
        """Once she has finished asking, the next few seconds of speech are the answer (no "Friday" needed)."""
        def wait() -> None:
            end = time.time() + 2  # the question may still be queued for speaking
            while not events.speaking.is_set() and time.time() < end and not self._stop.is_set():
                time.sleep(0.05)
            end = time.time() + 120
            while events.speaking.is_set() and time.time() < end and not self._stop.is_set():
                time.sleep(0.05)
            self._awaiting_command_until = time.time() + REPLY_WINDOW_S

        threading.Thread(target=wait, daemon=True, name="await-reply").start()

    def _ask_for_command(self) -> None:
        self._awaiting_command_until = time.time() + FOLLOWUP_WINDOW_S
        events.bus.publish("transcript", "Yes?")
        events.bus.publish("state", events.LISTENING)

    # ---- recognising Friday's own voice ------------------------------------------
    def _remember_spoken(self, text: str) -> None:
        now = time.monotonic()
        self._spoken = [(t, s) for t, s in self._spoken if now - t < SPOKEN_MEMORY_S] + [(now, str(text))]

    def is_echo(self, text: str) -> bool:
        """True if what the mic heard is probably Friday's own voice from the speakers."""
        words = _WORD.findall(text.lower())
        now = time.monotonic()
        said = {w for t, s in self._spoken if now - t < SPOKEN_MEMORY_S for w in _WORD.findall(s.lower())}
        if not words or not said:
            return False
        if len(words) >= 3:  # a phrase: echo if it mostly repeats what she said
            return sum(w in said for w in words) / len(words) >= 0.6
        if confirmation.pending and all(w in _ANSWER_WORDS for w in words):
            return False  # "yes" alone is an answer, even though her question ends "Say yes or no."
        return all(w in said for w in words)

    def _record_utterance(self, threshold: float) -> tuple[np.ndarray, bool] | None:
        """Block until one utterance is captured: (audio, whether Friday was talking). None if stopped.

        While Friday talks, an utterance has to be clearly louder than her own voice in the mic, and is cut off
        sooner: only her name, "stop" or a yes/no answer will be acted on."""
        chunks: list[np.ndarray] = []
        speaking = False
        during = False
        silence = 0.0
        started = 0.0
        while not self._stop.is_set() and not self._restart.is_set():
            block = self._next_block()
            if block is None:
                continue
            rms = float(np.sqrt(np.mean(block ** 2)))
            talking = events.speaking.is_set()
            if talking and not self.barge_in:  # interrupting is off: don't listen to ourselves at all
                speaking, chunks, silence = False, [], 0.0
                continue
            if talking:
                level = max(threshold * 2, self._echo_level * BARGE_FACTOR)
                if not speaking:  # learn how loud her voice is in the mic
                    self._echo_level = self._echo_level * 0.95 + rms * 0.05
            else:
                level = threshold
                events.bus.publish("level", min(1.0, rms / (threshold * 4)))  # while she talks, her voice drives it
            loud = rms > level
            if not speaking:
                if loud:
                    speaking, during, started, silence = True, talking, time.time(), 0.0
                    chunks = [block]
                continue
            chunks.append(block)
            silence = 0.0 if loud else silence + BLOCK / SAMPLE_RATE
            limit = MAX_BARGE_UTTERANCE_S if during else MAX_UTTERANCE_S
            too_long = time.time() - started > limit
            if silence >= END_SILENCE_S or too_long:
                duration = len(chunks) * BLOCK / SAMPLE_RATE - silence
                if not during:
                    events.bus.publish("level", 0.0)
                if duration >= MIN_SPEECH_S:
                    return np.concatenate(chunks), during
                speaking = False
                chunks = []
        return None

    def _dispatch(self, command: str) -> None:
        events.bus.publish("transcript", command)
        events.bus.publish("state", events.IDLE)
        self.on_command(command)


def has_voice(audio: np.ndarray, min_seconds: float = MIN_VOICE_S) -> bool:
    """Whether the audio contains speech, using the Silero voice detector that comes with faster-whisper (about
    10 ms for a few seconds of audio, against hundreds for transcription). If the detector can't run, assume
    speech, so listening never breaks because of it."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        found = get_speech_timestamps(audio, VadOptions(min_speech_duration_ms=int(min_seconds * 1000)))
        return sum(s["end"] - s["start"] for s in found) >= min_seconds * SAMPLE_RATE
    except Exception:
        return True


def _sounddevice():
    """The audio library, loaded on first use. Loading it starts PortAudio, which fails on a machine without a
    working sound system; importing it at the top would stop Friday from starting at all. Here the failure
    becomes an error in the HUD, and typing still works."""
    import sounddevice

    return sounddevice
