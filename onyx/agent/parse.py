"""Parsing model output into tool calls, tolerant of small-model mistakes.

Qwen-style models emit tool calls as
    <tool_call>
    {"name": "open_app", "arguments": {"name": "Safari"}}
    </tool_call>
Small models sometimes drop the closing tag, use single quotes, leave trailing
commas, or emit the JSON with no tags at all. All of those are recovered here.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from typing import Callable

OPEN, CLOSE = "<tool_call>", "</tool_call>"
_THINK = re.compile(r"<think>.*?</think>", re.S)


@dataclass
class ToolCall:
    name: str
    arguments: dict = field(default_factory=dict)


@dataclass
class Parsed:
    text: str  # what the user should see or hear
    calls: list[ToolCall]
    errors: list[str]


def loads_lenient(s: str) -> object:
    s = s.strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    fixed = re.sub(r",\s*([}\]])", r"\1", s)
    try:
        return json.loads(fixed)
    except json.JSONDecodeError:
        pass
    try:  # Python-literal style: single quotes, True/False/None
        return ast.literal_eval(fixed)
    except (ValueError, SyntaxError):
        pass
    # Trim junk after the last closing brace (e.g. a stray "</tool_call" fragment).
    end = fixed.rfind("}")
    if end > 0 and end != len(fixed) - 1:
        return loads_lenient(fixed[: end + 1])
    raise ValueError("not valid JSON")


def _to_call(obj: object) -> ToolCall:
    if not isinstance(obj, dict) or "name" not in obj:
        raise ValueError('expected {"name": ..., "arguments": {...}}')
    args = obj.get("arguments", obj.get("parameters", {}))
    if isinstance(args, str):
        args = loads_lenient(args) if args.strip() else {}
    if not isinstance(args, dict):
        raise ValueError("arguments must be an object")
    return ToolCall(str(obj["name"]).strip(), args)


def parse_output(raw: str) -> Parsed:
    raw = _THINK.sub("", raw)
    calls: list[ToolCall] = []
    errors: list[str] = []
    text_parts: list[str] = []
    pos = 0
    while True:
        i = raw.find(OPEN, pos)
        if i < 0:
            text_parts.append(raw[pos:])
            break
        text_parts.append(raw[pos:i])
        j = raw.find(CLOSE, i)
        body = raw[i + len(OPEN) : j if j >= 0 else len(raw)]
        try:
            calls.append(_to_call(loads_lenient(body)))
        except ValueError as e:
            errors.append(f"Could not parse tool call ({e}): {body.strip()[:200]}")
        if j < 0:
            break
        pos = j + len(CLOSE)
    text = "".join(text_parts).strip()
    # Untagged JSON tool call as the whole reply.
    if not calls and text.startswith("{") and '"name"' in text:
        try:
            calls.append(_to_call(loads_lenient(text)))
            text = ""
        except ValueError:
            pass
    return Parsed(text=text, calls=calls, errors=errors)


def _partial_suffix(buf: str, tag: str) -> int:
    """Length of the longest suffix of buf that is a prefix of tag."""
    for n in range(min(len(tag) - 1, len(buf)), 0, -1):
        if buf.endswith(tag[:n]):
            return n
    return 0


class VisibleTextStream:
    """Turns raw token deltas into user-visible text, hiding tool-call markup,
    so speech can start before the model has finished generating."""

    def __init__(self, emit: Callable[[str], None]) -> None:
        self.emit = emit
        self.buf = ""
        self.in_call = False
        self.suppressed = False  # reply looks like bare JSON; never speak it
        self.started = False
        self.emitted = False

    def _out(self, s: str) -> None:
        if not s:
            return
        if not self.started:
            stripped = s.lstrip()
            if not stripped:
                return
            self.started = True
            if stripped.startswith("{"):
                self.suppressed = True
            s = stripped
        if not self.suppressed:
            self.emitted = True
            self.emit(s)

    def feed(self, delta: str) -> None:
        self.buf += delta
        while True:
            if self.in_call:
                j = self.buf.find(CLOSE)
                if j < 0:
                    self.buf = self.buf[-(len(CLOSE) - 1) :]
                    return
                self.buf = self.buf[j + len(CLOSE) :]
                self.in_call = False
                continue
            i = self.buf.find(OPEN)
            if i >= 0:
                self._out(self.buf[:i])
                self.buf = self.buf[i + len(OPEN) :]
                self.in_call = True
                continue
            hold = max(_partial_suffix(self.buf, OPEN), _partial_suffix(self.buf, "<think>"))
            self._out(self.buf[: len(self.buf) - hold])
            self.buf = self.buf[len(self.buf) - hold :]
            return

    def flush(self) -> None:
        if not self.in_call:
            self._out(self.buf)
        self.buf = ""
