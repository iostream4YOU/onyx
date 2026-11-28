"""Microphone capture with automatic endpointing.

Calibrates to the room's noise floor, starts recording when speech begins (with
a short pre-roll so the first syllable isn't clipped), and stops after a pause.
"""

from __future__ import annotations

import collections
import queue
import time
from typing import Callable

import numpy as np

SR = 16_000
BLOCK = 480  # 30 ms


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x)) + 1e-12))


class Mic:
    def __init__(self, silence_ms: int = 700, max_seconds: float = 15.0) -> None:
        self.silence_ms = silence_ms
        self.max_seconds = max_seconds
        self.last_end_time = 0.0  # perf_counter when the last utterance ended

    def record(
        self,
        start_timeout: float | None = 8.0,
        on_start: Callable[[], None] | None = None,
        stop_flag: Callable[[], bool] | None = None,
        on_level: Callable[[float], None] | None = None,
    ) -> np.ndarray | None:
        """Block until one utterance is captured. Returns 16 kHz mono float32,
        or None if nobody spoke before start_timeout."""
        import sounddevice as sd

        q: queue.Queue[np.ndarray] = queue.Queue()

        def cb(indata, frames, t, status):
            q.put(indata[:, 0].copy())

        with sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=BLOCK, callback=cb):
            calib = [rms(q.get(timeout=3)) for _ in range(10)]
            floor = float(np.median(calib))
            thresh = max(floor * 3.0, 0.006)
            pre: collections.deque[np.ndarray] = collections.deque(maxlen=12)
            frames: list[np.ndarray] = []
            started = False
            loud = silent = 0
            t0 = time.perf_counter()
            while True:
                if stop_flag and stop_flag():
                    return None
                try:
                    x = q.get(timeout=2)
                except queue.Empty:
                    return None
                level = rms(x)
                if on_level:
                    on_level(level)
                if not started:
                    pre.append(x)
                    loud = loud + 1 if level > thresh else 0
                    if loud >= 3:  # ~90 ms of speech
                        started = True
                        frames.extend(pre)
                        if on_start:
                            on_start()
                    elif start_timeout is not None and time.perf_counter() - t0 > start_timeout:
                        return None
                    else:
                        # Slowly track a changing room (fan turning on, etc.).
                        floor = 0.98 * floor + 0.02 * level
                        thresh = max(floor * 3.0, 0.006)
                    continue
                frames.append(x)
                silent = silent + 1 if level < thresh * 0.8 else 0
                if silent * 30 >= self.silence_ms or len(frames) * 30 >= self.max_seconds * 1000:
                    break
        self.last_end_time = time.perf_counter()
        return np.concatenate(frames)
