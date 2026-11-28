"""Streaming text to speech.

Text arrives token by token from the model. It's cut into sentences, and each
sentence goes through a pipeline:

    sentence queue -> synthesis thread (Kokoro, CPU) -> audio queue -> playback thread

so sentence 2 is being generated while sentence 1 plays. ONYX starts talking
as soon as the first sentence exists, with no gaps between sentences.
`stop()` cuts speech off within one 50 ms audio block (barge-in).

The neural voice (Kokoro-82M) is the default. If it can't load, or a macOS
voice name is configured, the system `say` voice is used instead.
"""

from __future__ import annotations

import functools
import os
import queue
import re
import subprocess
import sys
import threading
import time

import numpy as np

from onyx.voice.speech_text import to_speech

_SENT_END = re.compile(r"(?<=[.!?])\s+|\n+")
BLOCK = 1200  # 50 ms at 24 kHz
PAUSE_S = 0.12  # breath between sentences


@functools.lru_cache(maxsize=1)
def best_voice(preferred: str = "") -> str:
    """Pick the most natural installed macOS voice (Premium > Enhanced > Samantha)."""
    if preferred:
        return preferred
    try:
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return ""
    voices = []
    for line in out.splitlines():
        m = re.match(r"^(.+?)\s{2,}(en[_-]\w+)\s", line)
        if m:
            voices.append((m.group(1).strip(), m.group(2)))
    for tag in ("(Premium)", "(Enhanced)"):
        for name, loc in voices:
            if tag in name and loc.startswith(("en_US", "en_GB", "en-US", "en-GB")):
                return name
    names = [n for n, _ in voices]
    for fallback in ("Samantha", "Ava", "Daniel", "Karen"):
        if fallback in names:
            return fallback
    return ""


class SystemVoice:
    """macOS `say`: always available, less natural."""

    neural = False

    def __init__(self, voice: str = "", rate: int = 195) -> None:
        self.voice = best_voice(voice)
        self.rate = rate
        self.name = f"macOS {self.voice or 'default'}"

    def speak(self, text: str, cancelled) -> None:
        cmd = ["say", "-r", str(self.rate)] + (["-v", self.voice] if self.voice else []) + [text]
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while proc.poll() is None:
            if cancelled():
                proc.terminate()
                break
            time.sleep(0.02)


def load_engine(voice: str = ""):
    """Neural voice unless a macOS voice is requested or ONYX_TTS=system."""
    from onyx.voice.neural_tts import DEFAULT_VOICE, KokoroVoice, is_kokoro_voice

    if os.environ.get("ONYX_TTS", "").lower() == "system" or (voice and not is_kokoro_voice(voice)):
        return SystemVoice(voice)
    try:
        speed = float(os.environ.get("ONYX_VOICE_SPEED", "1.0"))
        engine = KokoroVoice(voice or DEFAULT_VOICE, speed=speed)
        engine.name = f"Kokoro {engine.voice}"
        engine.neural = True
        return engine
    except Exception as e:  # missing model, no network on first run, ...
        print(f"[onyx] neural voice unavailable ({e}); using the macOS voice", file=sys.stderr)
        return SystemVoice()


class Speaker:
    def __init__(self, voice: str = "", rate: int = 195, engine=None, output=None) -> None:
        self.engine = engine if engine is not None else load_engine(voice)
        self.voice = getattr(self.engine, "voice", voice)
        self.name = getattr(self.engine, "name", "voice")
        self._output = output  # callable(np.ndarray, sample_rate, cancelled) for tests; default: sounddevice
        self._text_q: queue.Queue[tuple[int, str]] = queue.Queue()
        self._audio_q: queue.Queue[tuple[int, np.ndarray]] = queue.Queue(maxsize=4)
        self._gen = 0
        self._pending = 0
        self._cv = threading.Condition()
        self._buf = ""
        self._stream = None
        self.first_audio_at: float | None = None
        if getattr(self.engine, "neural", False):
            threading.Thread(target=self._synth_loop, daemon=True, name="onyx-tts-synth").start()
            threading.Thread(target=self._play_loop, daemon=True, name="onyx-tts-play").start()
        else:
            threading.Thread(target=self._say_loop, daemon=True, name="onyx-tts-say").start()

    # ------------------------------------------------------------------ input

    def feed(self, delta: str) -> None:
        """Add streamed text; complete sentences are queued right away."""
        self._buf += delta
        parts = _SENT_END.split(self._buf)
        for sentence in parts[:-1]:
            self._enqueue(sentence)
        self._buf = parts[-1]
        if len(self._buf) > 160:  # very long clause: speak at the last comma
            cut = self._buf.rfind(", ")
            if cut > 40:
                self._enqueue(self._buf[: cut + 1])
                self._buf = self._buf[cut + 2 :]

    def flush(self) -> None:
        if self._buf.strip():
            self._enqueue(self._buf)
        self._buf = ""

    def say(self, text: str) -> None:
        self.feed(text)
        self.flush()

    def _enqueue(self, s: str) -> None:
        s = to_speech(s)
        if not s or not re.search(r"\w", s):
            return
        with self._cv:
            self._pending += 1
        self._text_q.put((self._gen, s))

    def _done(self) -> None:
        with self._cv:
            self._pending = max(0, self._pending - 1)
            self._cv.notify_all()

    # ------------------------------------------------------------------ workers

    def _synth_loop(self) -> None:
        while True:
            gen, text = self._text_q.get()
            if gen != self._gen:
                self._done()
                continue
            try:
                audio = self.engine.synth(text)
            except Exception as e:
                print(f"[onyx] speech synthesis failed: {e}", file=sys.stderr)
                self._done()
                continue
            if gen != self._gen:
                self._done()
                continue
            pause = np.zeros(int(PAUSE_S * self.engine.sample_rate), dtype=np.float32)
            self._audio_q.put((gen, np.concatenate([audio, pause])))

    def _play_loop(self) -> None:
        while True:
            gen, audio = self._audio_q.get()
            if gen == self._gen:
                if self.first_audio_at is None:
                    self.first_audio_at = time.perf_counter()
                try:
                    self._play(audio, lambda g=gen: g != self._gen)
                except Exception as e:
                    print(f"[onyx] audio playback failed: {e}", file=sys.stderr)
                    self._stream = None
            self._done()

    def _play(self, audio: np.ndarray, cancelled) -> None:
        sr = self.engine.sample_rate
        if self._output is not None:
            self._output(audio, sr, cancelled)
            return
        self.play_local(audio, sr, cancelled)

    def play_local(self, audio: np.ndarray, sr: int, cancelled) -> None:
        """Play through the default output device (no echo cancellation)."""
        import sounddevice as sd

        if self._stream is None:
            self._stream = sd.OutputStream(samplerate=sr, channels=1, dtype="float32", blocksize=BLOCK)
            self._stream.start()
        for i in range(0, len(audio), BLOCK):
            if cancelled():
                return
            self._stream.write(audio[i : i + BLOCK].reshape(-1, 1))

    def _say_loop(self) -> None:
        while True:
            gen, text = self._text_q.get()
            if gen == self._gen:
                if self.first_audio_at is None:
                    self.first_audio_at = time.perf_counter()
                self.engine.speak(text, lambda g=gen: g != self._gen)
            self._done()

    # ------------------------------------------------------------------ control

    def stop(self) -> None:
        """Barge-in: drop everything queued and cut off the current sentence."""
        self._buf = ""
        self._gen += 1  # workers skip anything from the old generation

    def wait(self, timeout: float | None = None) -> None:
        end = None if timeout is None else time.monotonic() + timeout
        with self._cv:
            while self._pending > 0:
                remaining = None if end is None else end - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return
                self._cv.wait(remaining if remaining is not None else 0.5)

    @property
    def speaking(self) -> bool:
        with self._cv:
            return self._pending > 0
