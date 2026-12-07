"""Audio through the notch app's echo-cancelling audio engine.

The SwiftUI app runs AVAudioEngine with Apple's voice processing (the echo
cancellation FaceTime uses). It streams the cleaned mic signal here (16 kHz
int16, base64 in JSON lines) and plays ONYX's speech for us, so the canceller
knows exactly what to remove. That is what lets ONYX listen while it talks.
"""

from __future__ import annotations

import base64
import queue
import threading
import time

import numpy as np

BLOCK = 480  # 30 ms at 16 kHz, the unit the listener works in
PLAY_CHUNK_S = 0.25


class AppAudio:
    def __init__(self, send) -> None:
        self.send = send
        self.ready = False
        self.aec = False
        self._blocks: queue.Queue[np.ndarray] = queue.Queue(maxsize=600)  # ~18 s of backlog at most
        self._carry = np.zeros(0, dtype=np.float32)
        self._next_id = 0
        self._played = 0  # highest chunk id the app has finished playing
        self._cv = threading.Condition()

    # ------------------------------------------------------------------ mic (app -> engine)

    def feed_mic(self, b64: str) -> None:
        pcm = np.frombuffer(base64.b64decode(b64), dtype=np.int16).astype(np.float32) / 32768.0
        audio = np.concatenate([self._carry, pcm])
        n = len(audio) // BLOCK
        for i in range(n):
            blk = audio[i * BLOCK : (i + 1) * BLOCK]
            try:
                self._blocks.put_nowait(blk)
            except queue.Full:  # the engine fell behind: drop the oldest audio, keep the newest
                try:
                    self._blocks.get_nowait()
                except queue.Empty:
                    pass
                self._blocks.put_nowait(blk)
        self._carry = audio[n * BLOCK :]

    def read(self, timeout: float = 1.0) -> np.ndarray | None:
        try:
            return self._blocks.get(timeout=timeout)
        except queue.Empty:
            return None

    def drain(self) -> None:
        while True:
            try:
                self._blocks.get_nowait()
            except queue.Empty:
                return

    def take_pending_input(self) -> list[np.ndarray]:
        """Collect packets already received for the held key, including a partial final block."""
        frames = []
        while True:
            try:
                frames.append(self._blocks.get_nowait())
            except queue.Empty:
                break
        if self._carry.size:
            frames.append(self._carry)
            self._carry = np.empty(0, dtype=np.float32)
        return frames

    def input_stopped(self) -> None:
        """Discard late packets and any partial block when the app releases the device."""
        self.ready = False
        self.drain()
        self._carry = np.empty(0, dtype=np.float32)

    # ------------------------------------------------------------------ speech (engine -> app)

    def on_played(self, chunk_id: int) -> None:
        with self._cv:
            self._played = max(self._played, chunk_id)
            self._cv.notify_all()

    def play(self, audio: np.ndarray, sample_rate: int, cancelled) -> None:
        """Speaker output: hand the audio to the app and block until it has been played,
        or stop it immediately if cancelled (barge-in)."""
        pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
        step = int(sample_rate * PLAY_CHUNK_S)
        last = 0
        for i in range(0, len(pcm), step):
            if cancelled():
                self.send("stop_audio")
                return
            self._next_id += 1
            last = self._next_id
            self.send("play", id=last, sr=sample_rate, pcm=base64.b64encode(pcm[i : i + step].tobytes()).decode())
        deadline = time.monotonic() + len(pcm) / sample_rate + 3
        with self._cv:
            while self._played < last:
                if cancelled():
                    self.send("stop_audio")
                    return
                if time.monotonic() > deadline:  # the app never confirmed; don't hang
                    return
                self._cv.wait(0.02)
