"""Natural-sounding speech with Kokoro-82M, on-device.

Kokoro is an 82M-parameter neural TTS model (Apache-2.0) that sounds far more
human than the system voices. It runs on the CPU through ONNX Runtime, so it
doesn't compete with the language model for the GPU. Model and voices come from
Hugging Face's onnx-community organisation and are cached locally.
"""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

REPO = "onnx-community/Kokoro-82M-v1.0-ONNX"
MODEL_FILE = "onnx/model.onnx"
SAMPLE_RATE = 24_000

# The voices ONYX ships with, best first.
VOICES = {
    "af_heart": "Heart · American, female, warm (default)",
    "af_bella": "Bella · American, female, bright",
    "am_michael": "Michael · American, male",
    "am_fenrir": "Fenrir · American, male, deep",
    "bf_emma": "Emma · British, female",
    "bm_george": "George · British, male",
    "bm_fable": "Fable · British, male, storyteller",
}
DEFAULT_VOICE = "af_heart"


def is_kokoro_voice(name: str) -> bool:
    return bool(name) and name.split("_")[0] in {"af", "am", "bf", "bm"}


class KokoroVoice:
    """Thread-safe text -> float32 audio at 24 kHz."""

    def __init__(self, voice: str = DEFAULT_VOICE, speed: float = 1.0, cache_dir: Path | None = None,
                 allow_download: bool = True) -> None:
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from kokoro_onnx import Kokoro

        voice = voice if is_kokoro_voice(voice) else DEFAULT_VOICE
        local = not allow_download
        model = hf_hub_download(REPO, MODEL_FILE, local_files_only=local)
        voices_npz = self._voices_npz(cache_dir or Path.home() / ".onyx" / "kokoro", local, extra=voice)

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4  # leave cores for Whisper and the UI
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        session = ort.InferenceSession(model, opts, providers=["CPUExecutionProvider"])
        self.kokoro = Kokoro.from_session(session, str(voices_npz))
        self.voice = voice
        self.speed = speed
        self.sample_rate = SAMPLE_RATE
        self._lock = threading.Lock()

    @staticmethod
    def _voices_npz(cache_dir: Path, local_only: bool, extra: str) -> Path:
        """kokoro-onnx wants one .npz of voices; build it from the per-voice files."""
        from huggingface_hub import hf_hub_download

        cache_dir.mkdir(parents=True, exist_ok=True)
        wanted = list(dict.fromkeys(list(VOICES) + [extra]))
        out = cache_dir / "voices.npz"
        if out.exists():
            have = set(np.load(out).files)
            if all(v in have for v in wanted):
                return out
        arrays = {}
        for v in wanted:
            try:
                path = hf_hub_download(REPO, f"voices/{v}.bin", local_files_only=local_only)
            except Exception:
                continue
            arrays[v] = np.fromfile(path, dtype=np.float32).reshape(-1, 1, 256)
        if not arrays:
            raise RuntimeError("No Kokoro voices available")
        np.savez(out, **arrays)
        return out

    @property
    def lang(self) -> str:
        return "en-gb" if self.voice.startswith("b") else "en-us"

    def synth(self, text: str) -> np.ndarray:
        with self._lock:  # one ONNX run at a time
            samples, _ = self.kokoro.create(text, voice=self.voice, speed=self.speed, lang=self.lang)
        return np.asarray(samples, dtype=np.float32)
