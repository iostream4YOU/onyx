from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Callable, Protocol


@dataclass
class GenStats:
    prompt_tokens: int = 0  # tokens in the full prompt
    cached_tokens: int = 0  # of those, how many were reused from the KV cache
    prefill_ms: float = 0.0
    ttft_ms: float = 0.0  # time to first generated token
    gen_tokens: int = 0
    gen_tps: float = 0.0
    total_ms: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


class LLM(Protocol):
    name: str

    def generate(
        self,
        messages: list[dict],
        tools: list[dict],
        on_delta: Callable[[str], None] | None = None,
    ) -> tuple[str, GenStats]:
        """Return the raw completion text (tool calls included) and timing stats."""
        ...
