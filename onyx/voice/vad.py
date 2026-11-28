"""Streaming voice-activity detection: is someone speaking right now?

Energy alone can't tell speech from a fan, music or the faint echo of ONYX's own
voice that survives echo cancellation. Silero VAD (a tiny neural net bundled with
faster-whisper) can. It runs on 32 ms windows, about 0.1 ms each on the CPU, so it
can watch the mic continuously. An energy gate skips it on silent blocks.
"""

from __future__ import annotations

import numpy as np

WINDOW = 512  # Silero works on 512-sample windows at 16 kHz


class SpeechDetector:
    def __init__(self, threshold: float = 0.55) -> None:
        from faster_whisper.vad import get_vad_model

        self.model = get_vad_model()
        self.threshold = threshold
        self._tail = np.zeros(0, dtype=np.float32)
        self.last_prob = 0.0

    def prob(self, block: np.ndarray) -> float:
        """Speech probability for the newest audio (keeps a rolling 2-window context)."""
        audio = np.concatenate([self._tail, block.astype(np.float32)])
        self._tail = audio[-WINDOW:]
        n = (len(audio) // WINDOW) * WINDOW
        if n == 0:
            return self.last_prob
        if float(np.sqrt(np.mean(np.square(audio[-n:])) + 1e-12)) < 0.002:  # silence: skip the net
            self.last_prob = 0.0
            return 0.0
        out = self.model(audio[-n:][-2 * WINDOW:] if n >= 2 * WINDOW else audio[-n:])
        self.last_prob = float(np.max(out))
        return self.last_prob

    def is_speech(self, block: np.ndarray, threshold: float | None = None) -> bool:
        return self.prob(block) >= (threshold or self.threshold)
