"""Speech to text.

Default: NVIDIA Parakeet TDT 0.6B v3 (int8 ONNX) on the CPU. On an M2 it transcribes a
2 s phrase in ~55 ms and a 7 s sentence in ~150 ms, against 640-760 ms for Whisper small
on the GPU, which is what makes live captions while you speak practical. Whisper
(faster-whisper) stays as the fallback and for anyone who sets ONYX_ASR_MODEL=small.en.

Speech recognition uses NVIDIA Parakeet TDT 0.6B v3, licensed under CC-BY-4.0.
"""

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


PARAKEET = "nemo-parakeet-tdt-0.6b-v3"


def _parakeet():
    import os

    import onnx_asr
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.intra_op_num_threads = int(os.environ.get("ONYX_ASR_THREADS", "4"))
    # The plain CPU provider is ~4x faster here than Core ML, which splits this graph into 300+ pieces.
    return onnx_asr.load_model(PARAKEET, quantization="int8", providers=["CPUExecutionProvider"], sess_options=so)


class Transcriber:
    def __init__(self, model: str = "parakeet", extra_vocab: list[str] | None = None) -> None:
        import os

        self.backend = "whisper"
        self.parakeet = None
        if model in ("parakeet", "auto"):
            try:
                self.parakeet = _parakeet()
                self.backend, self.device, self.model, self.prompt = "parakeet", "cpu", None, ""
                return
            except Exception as e:  # onnx-asr missing or the model can't be fetched: use Whisper
                print(f"Parakeet unavailable ({e}); using Whisper", flush=True)
                model = "small.en"
        from faster_whisper import WhisperModel

        # The Metal backend transcribes ~1.8x faster than the CPU on an M2 (802 vs 1459 ms for a 6 s
        # sentence, identical text). It runs while the LLM is idle, so they don't compete.
        device = os.environ.get("ONYX_ASR_DEVICE", "auto")
        self.model = None
        if device in ("auto", "mps"):
            try:
                self.model = WhisperModel(model, device="mps", compute_type="float16")
                self.device = "mps"
            except Exception:
                self.model = None
        if self.model is None:
            self.model = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=4)
            self.device = "cpu"
        vocab = ", ".join((extra_vocab or [])[:40])
        self.prompt = BIAS + (f" Apps: {vocab}." if vocab else "")

    def transcribe(self, audio: np.ndarray) -> tuple[str, float]:
        t0 = time.perf_counter()
        if self.parakeet is not None:
            text = str(self.parakeet.recognize(np.asarray(audio, dtype=np.float32), sample_rate=16000) or "").strip()
            ms = (time.perf_counter() - t0) * 1000
            return ("" if text.lower().strip(" .!?") in {h.strip(" .!?") for h in HALLUCINATIONS} else text), ms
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


def quiet_speech_retry(audio: np.ndarray) -> np.ndarray | None:
    """Prepare one louder pass for a quiet manual command that came back empty."""
    peak = float(np.max(np.abs(audio)))
    if not 0.004 <= peak < 0.12:
        return None
    boosted = audio * min(8.0, 0.35 / peak)
    return boosted if has_speech(boosted) else None


def has_speech(audio: np.ndarray) -> bool:
    """Require multiple speech frames before treating an uncertain recognition as a request."""
    from onyx.voice.vad import SpeechDetector

    detector = SpeechDetector()
    hits = 0
    for start in range(0, len(audio), 480):
        if detector.is_speech(audio[start : start + 480], 0.65):
            hits += 1
            if hits >= 5:
                return True
    return False
