"""On-device LLM via Apple MLX, with KV-cache reuse across turns.

The expensive part of a local agent is prefill: the system prompt plus ~40 tool
schemas is several thousand tokens, and re-reading it every turn on an 8 GB M2
would cost many seconds per request. This backend keeps one KV cache alive and,
on each call, reuses the longest prefix it has already processed, so a new turn
only pays for the tokens that are actually new (usually under a hundred).
"""

from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path
from typing import Callable

from onyx.llm.base import GenStats


def _common_prefix(a: list[int], b: list[int]) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


class MLXModel:
    def __init__(self, repo: str, max_tokens: int = 400, temperature: float = 0.3, adapter_path: str | None = None,
                 kv_bits: int = 8) -> None:
        import mlx.core as mx
        from mlx_lm import load
        from mlx_lm.models.cache import make_prompt_cache
        from mlx_lm.sample_utils import make_sampler

        self._mx = mx
        self.name = repo + (f"+{adapter_path}" if adapter_path else "")
        self.adapter_path = adapter_path
        self.max_tokens = max_tokens
        # Load straight from the local copy when the model is already downloaded: asking the Hub for
        # updates on every (on-demand) load costs network time and fails offline.
        try:
            from huggingface_hub import snapshot_download

            source = snapshot_download(repo, local_files_only=True)
        except Exception:
            source = repo
        self.model, self.tokenizer = load(source, adapter_path=adapter_path)
        self._make_cache = lambda: make_prompt_cache(self.model)
        self.cache = self._make_cache()
        self.cached_tokens: list[int] = []
        self.last_prefill_from_disk = False
        self.sampler = make_sampler(temp=temperature, top_p=0.8, top_k=20)
        self._lock = threading.RLock()  # one generation (or warm-up) at a time
        # 8-bit KV cache: the ~6k-token prompt cache drops from ~0.9 GB to ~0.5 GB. 0 keeps 16-bit.
        self.kv_bits = kv_bits or None
        self.kv_group = 64

    def _quantize_cache(self) -> None:
        if self.kv_bits:
            self.cache = [c.to_quantized(group_size=self.kv_group, bits=self.kv_bits)
                          if hasattr(c, "to_quantized") and getattr(c, "offset", 0) > 0 else c for c in self.cache]

    def memory(self) -> dict:
        """MLX memory in MB: live arrays, the allocator's reusable buffer cache, and the peak."""
        mx = self._mx
        return {"active": round(mx.get_active_memory() / 1e6), "cache": round(mx.get_cache_memory() / 1e6),
                "peak": round(mx.get_peak_memory() / 1e6)}

    def warm(self) -> float:
        """Page the model back into memory before it's needed.

        On an 8 GB Mac, macOS compresses an idle model's memory (here 2.9 of 3.9 GB), and the next
        request first spends ~20 s decompressing it. Running one token through the cached prompt
        touches every weight and the whole prompt cache, so calling this as soon as the user starts
        talking or opens the panel hides most of that behind their speaking or typing."""
        if not self._lock.acquire(blocking=False):
            return 0.0  # a generation is running: the memory is already being used
        try:
            from mlx_lm.models.cache import can_trim_prompt_cache, trim_prompt_cache

            if not self.cached_tokens or not can_trim_prompt_cache(self.cache):
                return 0.0
            t0 = time.perf_counter()
            mx = self._mx
            logits = self.model(mx.array([self.cached_tokens[-1]])[None], cache=self.cache)
            mx.eval(logits)
            trim_prompt_cache(self.cache, 1)
            return (time.perf_counter() - t0) * 1000
        finally:
            self._lock.release()

    # ------------------------------------------------------------------ helpers

    def render(self, messages: list[dict], tools: list[dict] | None, add_generation_prompt: bool = True) -> str:
        return self.tokenizer.apply_chat_template(
            messages, tools=tools or None, add_generation_prompt=add_generation_prompt, tokenize=False
        )

    def encode(self, text: str) -> list[int]:
        return list(self.tokenizer.encode(text, add_special_tokens=False))

    def _cache_len(self) -> int:
        try:
            return int(self.cache[0].offset)
        except Exception:
            return -1

    def _align_cache(self, prompt: list[int]) -> int:
        """Trim the KV cache to the longest prefix shared with `prompt`.
        Returns how many prompt tokens are already in the cache."""
        from mlx_lm.models.cache import can_trim_prompt_cache, trim_prompt_cache

        common = _common_prefix(self.cached_tokens, prompt)
        if common >= len(prompt):  # need at least one fresh token to sample from
            common = len(prompt) - 1
        extra = len(self.cached_tokens) - common
        if extra > 0:
            if can_trim_prompt_cache(self.cache):
                trim_prompt_cache(self.cache, extra)
            else:
                self.cache = self._make_cache()
                common = 0
        self.cached_tokens = self.cached_tokens[:common]
        return common

    def prefill(self, messages: list[dict], tools: list[dict] | None, cache_dir: Path | None = None) -> float:
        """Process the static prefix (system prompt + tool schemas) ahead of time.

        The resulting KV cache is saved to disk, keyed by a hash of the model and
        the exact prefix tokens, so later launches load it in well under a second
        instead of re-reading ~4k tokens. Returns milliseconds spent."""
        from mlx_lm.models.cache import load_prompt_cache, save_prompt_cache

        mx = self._mx
        t0 = time.perf_counter()
        tokens = self.encode(self.render(messages, tools, add_generation_prompt=False))
        key = hashlib.sha256((self.name + f"|kv{self.kv_bits or 16}|" + ",".join(map(str, tokens))).encode()).hexdigest()[:16]
        path = Path(cache_dir) / f"prefix-{key}.safetensors" if cache_dir else None

        loaded = False
        if path is not None and path.exists():
            try:
                self.cache = load_prompt_cache(str(path))
                self.cached_tokens = tokens
                loaded = True
            except Exception:
                path.unlink(missing_ok=True)
        if not loaded:
            start = self._align_cache(tokens + [0])  # +[0] so the whole prefix is kept
            for i in range(start, len(tokens), 512):
                self.model(mx.array(tokens[i : i + 512])[None], cache=self.cache)
                mx.eval([c.state for c in self.cache])
            self.cached_tokens = tokens
            self._quantize_cache()
            mx.eval([c.state for c in self.cache])
            if path is not None:
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    for old in path.parent.glob("prefix-*.safetensors"):
                        old.unlink(missing_ok=True)
                    save_prompt_cache(str(path), self.cache, {"model": self.name, "tokens": str(len(tokens))})
                except Exception:
                    pass  # the disk cache is an optimisation; never fail startup over it

        # Run a couple of decode steps so Metal compiles the generation kernels now,
        # not during the user's first request. The next call trims these tokens off.
        self.generate(messages + [{"role": "user", "content": "hi"}], tools, max_tokens=2)
        self.last_prefill_from_disk = loaded
        return (time.perf_counter() - t0) * 1000

    # ------------------------------------------------------------------ main API

    def generate(
        self,
        messages: list[dict],
        tools: list[dict],
        on_delta: Callable[[str], None] | None = None,
        max_tokens: int | None = None,
    ) -> tuple[str, GenStats]:
        with self._lock:
            return self._generate(messages, tools, on_delta, max_tokens)

    def _generate(self, messages, tools, on_delta=None, max_tokens=None) -> tuple[str, GenStats]:
        from mlx_lm import stream_generate

        t0 = time.perf_counter()
        prompt = self.encode(self.render(messages, tools))
        reused = self._align_cache(prompt)
        suffix = prompt[reused:]

        stats = GenStats(prompt_tokens=len(prompt), cached_tokens=reused)
        out_tokens: list[int] = []
        text_parts: list[str] = []
        first = None
        last = None
        try:
            for resp in stream_generate(
                self.model,
                self.tokenizer,
                prompt=suffix,
                max_tokens=max_tokens or self.max_tokens,
                sampler=self.sampler,
                prompt_cache=self.cache,
                kv_bits=self.kv_bits,
                kv_group_size=self.kv_group,
                quantized_kv_start=0,
            ):
                if first is None:
                    first = time.perf_counter()
                out_tokens.append(resp.token)
                if resp.text:
                    text_parts.append(resp.text)
                    if on_delta:
                        on_delta(resp.text)
                last = resp
        finally:
            # Record exactly which tokens the cache now holds.
            known = prompt + out_tokens
            n = self._cache_len()
            if 0 <= n <= len(known):
                self.cached_tokens = known[:n]
            else:
                self.cache = self._make_cache()
                self.cached_tokens = []

        end = time.perf_counter()
        stats.ttft_ms = ((first or end) - t0) * 1000
        stats.prefill_ms = stats.ttft_ms
        stats.gen_tokens = len(out_tokens)
        stats.gen_tps = float(getattr(last, "generation_tps", 0.0) or 0.0)
        stats.total_ms = (end - t0) * 1000
        return "".join(text_parts), stats
