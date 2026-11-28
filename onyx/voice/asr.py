"""Speech to text with faster-whisper running locally on the CPU (int8), which
leaves the GPU free for the language model."""

from __future__ import annotations

import re
import time

import numpy as np

# Whisper invents these from silence or noise.
HALLUCINATIONS = {
    "", "you", "thank you", "thank you.", "thanks for watching", "thanks for watching!", "bye", "bye.",
    "okay", "okay.", ".", "so", "uh", "um", "hmm", "[blank_audio]", "(silence)",
}

BIAS = (
    "Onyx, open Spotify. Set the volume to 30. Remind me tomorrow at 5pm. "
    "What's on my calendar? Move the PDF to Documents. Text Priya I'm running late."
)


class Transcriber:
    def __init__(self, model: str = "small.en", extra_vocab: list[str] | None = None) -> None:
        from faster_whisper import WhisperModel

        self.model = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=4)
        vocab = ", ".join((extra_vocab or [])[:40])
        self.prompt = BIAS + (f" Apps: {vocab}." if vocab else "")

    def transcribe(self, audio: np.ndarray) -> tuple[str, float]:
        t0 = time.perf_counter()
        segments, _ = self.model.transcribe(
            audio,
            language="en",
            beam_size=1,
            vad_filter=True,
            initial_prompt=self.prompt,
            condition_on_previous_text=False,
            without_timestamps=True,
        )
        text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.7).strip()
        ms = (time.perf_counter() - t0) * 1000
        if text.lower().strip(" .!?") in {h.strip(" .!?") for h in HALLUCINATIONS}:
            return "", ms
        return text, ms


def strip_wake_word(text: str, wake_words: list[str]) -> str | None:
    """If the utterance starts with a wake word, return the rest; otherwise None.
    Tolerates common mishearings of "Onyx"."""
    variants = set()
    for w in wake_words:
        w = w.lower()
        variants.add(w)
        if "onyx" in w:
            for alt in ("onix", "onex", "onyxx", "onnyx", "oniks", "on x", "on ex", "annex", "onyks"):
                variants.add(w.replace("onyx", alt))
    t = text.strip()
    low = t.lower()
    for v in sorted(variants, key=len, reverse=True):
        m = re.match(rf"^\W*(?:hey|ok|okay|hi)?\W*{re.escape(v.removeprefix('hey ').strip())}\b[\s,.!?]*", low)
        if m:
            return t[m.end():].strip()
    return None
