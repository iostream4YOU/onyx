"""Load the language model only when it's needed, and give the memory back when it isn't.

Instant commands (onyx.agent.fastpath) never touch the model, so most of the time the
2.3 GB of weights plus the prompt cache only sit in memory. On an 8 GB Mac that gets
the model compressed or swapped out by macOS, and the next request then spends ~20 s
paging it back in, while everything else on the Mac slows down too.

Reloading from disk is far cheaper than that: the weights stream in at SSD speed and
the prompt cache is a 0.5 GB file (see MLXModel.prefill), about 1-2 s together. So the
model is loaded on first use (or as soon as the user starts talking, via warm()), and
unloaded after a few idle minutes.
"""

from __future__ import annotations

import gc
import threading
import time
from typing import Callable


class LazyLLM:
    def __init__(self, factory: Callable[[], object], idle_s: float = 180, on_state: Callable[[str], None] | None = None,
                 log: Callable[[str], None] = print) -> None:
        self._factory = factory
        self.idle_s = idle_s
        self.on_state = on_state or (lambda state: None)  # "loading" | "loaded" | "unloaded"
        self.log = log
        self._llm = None
        self._prefill_args: tuple | None = None
        self._lock = threading.RLock()     # loading/unloading/generating never overlap
        self._last_used = time.time()
        self._stop = threading.Event()
        self.name = "lazy"
        if idle_s > 0:
            threading.Thread(target=self._idle_loop, daemon=True, name="onyx-llm-idle").start()

    # ------------------------------------------------------------------ state

    @property
    def loaded(self) -> bool:
        return self._llm is not None

    def _ensure(self):
        with self._lock:
            if self._llm is None:
                t0 = time.perf_counter()
                self.on_state("loading")
                llm = self._factory()
                if self._prefill_args is not None:
                    messages, tools, cache_dir = self._prefill_args
                    llm.prefill(messages, tools, cache_dir=cache_dir)
                self._llm = llm
                self.name = getattr(llm, "name", "model")
                self.log(f"model loaded in {time.perf_counter() - t0:.1f} s")
                self.on_state("loaded")
            self._last_used = time.time()
            return self._llm

    def unload(self) -> bool:
        if not self._lock.acquire(blocking=False):
            return False  # in use
        try:
            if self._llm is None:
                return False
            self._llm = None
            gc.collect()
            try:
                import mlx.core as mx

                mx.clear_cache()
            except Exception:
                pass
            self.log("model unloaded (idle)")
            self.on_state("unloaded")
            return True
        finally:
            self._lock.release()

    def _idle_loop(self) -> None:
        while not self._stop.wait(15):
            if self._llm is not None and time.time() - self._last_used > self.idle_s:
                self.unload()

    def close(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------ the LLM interface

    def prefill(self, messages, tools, cache_dir=None) -> float:
        """Remember what to prefill; it happens (from the disk cache, usually) when the model loads."""
        self._prefill_args = (messages, tools, cache_dir)
        return 0.0

    def generate(self, messages, tools, on_delta=None, max_tokens=None):
        with self._lock:
            llm = self._ensure()
            try:
                return llm.generate(messages, tools, on_delta=on_delta, max_tokens=max_tokens)
            finally:
                self._last_used = time.time()

    def warm(self) -> float:
        """The user is about to ask something: load the model now (in the caller's thread)."""
        t0 = time.perf_counter()
        llm = self._ensure()
        warm = getattr(llm, "warm", None)
        if warm:
            warm()
        return (time.perf_counter() - t0) * 1000

    def memory(self) -> dict:
        llm = self._llm
        return llm.memory() if llm is not None and hasattr(llm, "memory") else {"active": 0, "cache": 0, "peak": 0}

    @property
    def sampler(self):
        return self._ensure().sampler

    @sampler.setter
    def sampler(self, value) -> None:
        self._ensure().sampler = value
