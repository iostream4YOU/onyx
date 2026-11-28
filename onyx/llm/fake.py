"""A scripted model for tests: replays canned completions, or calls a function."""

from __future__ import annotations

from typing import Callable

from onyx.llm.base import GenStats


class ScriptedLLM:
    name = "scripted"

    def __init__(self, script: list[str] | Callable[[list[dict]], str]) -> None:
        self.script = script
        self.calls: list[list[dict]] = []

    def generate(self, messages, tools, on_delta=None):
        self.calls.append([dict(m) for m in messages])
        if callable(self.script):
            out = self.script(messages)
        else:
            out = self.script.pop(0) if self.script else "Done."
        if on_delta:
            # Stream in small chunks so the stream filter is exercised.
            for i in range(0, len(out), 3):
                on_delta(out[i : i + 3])
        return out, GenStats(gen_tokens=len(out.split()))
