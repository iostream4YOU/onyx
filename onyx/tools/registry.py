"""Tool registry: turns plain typed Python functions into LLM tool schemas.

Every tool declares a risk level. The safety policy uses it to decide whether an
action runs on its own, needs the user's confirmation, or is blocked.
"""

from __future__ import annotations

import inspect
import re
import types
import typing
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Callable, Literal, get_args, get_origin


class Risk(IntEnum):
    READ = 0  # only observes
    CHANGE = 1  # changes state, but can be undone or is harmless
    DANGER = 2  # irreversible or outward-facing (sends, deletes, runs code): always confirmed


@dataclass
class ToolOutput:
    text: str
    undo: dict | None = None  # serializable inverse operation, executed by onyx.safety.journal
    summary: str | None = None  # one-line description for the action log


@dataclass
class Tool:
    name: str
    description: str
    fn: Callable[..., Any]
    parameters: dict
    risk: Risk
    untrusted: bool = False  # output can contain text written by someone other than the user
    risk_fn: Callable[[dict], Risk] | None = None  # can raise risk based on the arguments
    guard: Callable[[dict], str | None] | None = None  # returns a reason to block outright
    group: str = "general"
    max_output: int = 0  # per-tool output cap (0 = agent default)
    # Safe to run even after untrusted text entered the turn: it can't leak data to an attacker-chosen place.
    taint_safe: bool = False
    # Run by instant commands (with the full safety pipeline) but not offered to the model, so the model's
    # tool list stays exactly what its self-learned adapter was trained on.
    hidden: bool = False

    def risk_for(self, args: dict) -> Risk:
        if self.risk_fn is None:
            return self.risk
        try:
            return max(self.risk, self.risk_fn(args))
        except Exception:
            return Risk.DANGER

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def add(self, t: Tool) -> None:
        self._tools[t.name] = t

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return [n for n, t in self._tools.items() if not t.hidden]

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self._tools.values() if not t.hidden]

    def subset(self, names: typing.Iterable[str]) -> "ToolRegistry":
        r = ToolRegistry()
        for n in names:
            if n in self._tools:
                r.add(self._tools[n])
        return r

    def __iter__(self):
        return iter(self._tools.values())

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: str) -> bool:
        return name in self._tools


REGISTRY = ToolRegistry()


def tool(
    risk: Risk = Risk.READ,
    *,
    untrusted: bool = False,
    risk_fn: Callable[[dict], Risk] | None = None,
    guard: Callable[[dict], str | None] | None = None,
    name: str | None = None,
    registry: ToolRegistry | None = None,
    max_output: int = 0,
    taint_safe: bool = False,
    hidden: bool = False,
):
    """Register a function as a tool. The docstring's first paragraph is the
    description; an ``Args:`` section documents parameters."""

    def deco(fn):
        desc, arg_docs = parse_docstring(fn.__doc__ or "")
        params = schema_from_signature(fn, arg_docs)
        t = Tool(
            name=name or fn.__name__,
            description=desc,
            fn=fn,
            parameters=params,
            risk=risk,
            untrusted=untrusted,
            risk_fn=risk_fn,
            guard=guard,
            group=fn.__module__.rsplit(".", 1)[-1],
            max_output=max_output,
            taint_safe=taint_safe,
            hidden=hidden,
        )
        (registry if registry is not None else REGISTRY).add(t)
        fn.__onyx_tool__ = t
        return fn

    return deco


# ---------------------------------------------------------------- schema building


def parse_docstring(doc: str) -> tuple[str, dict[str, str]]:
    doc = inspect.cleandoc(doc)
    head, _, args_block = doc.partition("Args:")
    description = " ".join(head.split())
    arg_docs: dict[str, str] = {}
    current = None
    for line in args_block.splitlines():
        m = re.match(r"^\s*(\w+)\s*:\s*(.*)$", line)
        indent = len(line) - len(line.lstrip())
        if m and indent <= 4:
            current = m.group(1)
            arg_docs[current] = m.group(2).strip()
        elif current and line.strip():
            arg_docs[current] += " " + line.strip()
    return description, arg_docs


def _json_type(tp: Any) -> dict:
    origin = get_origin(tp)
    if origin is Literal:
        vals = list(get_args(tp))
        return {"type": _prim(type(vals[0])), "enum": vals}
    if origin in (typing.Union, types.UnionType):
        inner = [a for a in get_args(tp) if a is not type(None)]
        return _json_type(inner[0]) if inner else {"type": "string"}
    if origin in (list, tuple, set):
        args = get_args(tp)
        return {"type": "array", "items": _json_type(args[0] if args else str)}
    if origin is dict or tp is dict:
        return {"type": "object"}
    return {"type": _prim(tp)}


def _prim(tp: Any) -> str:
    return {str: "string", int: "integer", float: "number", bool: "boolean"}.get(tp, "string")


def schema_from_signature(fn: Callable, arg_docs: dict[str, str]) -> dict:
    hints = typing.get_type_hints(fn)
    props: dict[str, dict] = {}
    required: list[str] = []
    for pname, p in inspect.signature(fn).parameters.items():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        prop = _json_type(hints.get(pname, str))
        if pname in arg_docs:
            prop["description"] = arg_docs[pname]
        if p.default is inspect.Parameter.empty:
            required.append(pname)
        elif p.default not in (None, ""):
            prop["default"] = p.default
        props[pname] = prop
    schema = {"type": "object", "properties": props}
    if required:
        schema["required"] = required
    return schema


# ---------------------------------------------------------------- argument checking

_TRUE = {"true", "yes", "on", "1", "y", "enable", "enabled"}
_FALSE = {"false", "no", "off", "0", "n", "disable", "disabled"}


def validate_args(t: Tool, args: dict) -> tuple[dict, list[str]]:
    """Coerce model-produced arguments to the declared types. Small models often
    send "30" for an integer or "true" for a boolean; fix those instead of failing."""
    props = t.parameters.get("properties", {})
    clean: dict[str, Any] = {}
    errors: list[str] = []
    for key, val in (args or {}).items():
        if key not in props:
            continue  # drop hallucinated parameters silently
        spec = props[key]
        try:
            clean[key] = _coerce(val, spec)
        except ValueError as e:
            errors.append(f"{key}: {e}")
    for req in t.parameters.get("required", []):
        if req not in clean:
            errors.append(f"missing required argument '{req}'")
    return clean, errors


def _coerce(val: Any, spec: dict) -> Any:
    typ = spec.get("type", "string")
    if "enum" in spec:
        options = spec["enum"]
        if val in options:
            return val
        for o in options:
            if str(o).lower() == str(val).lower().strip():
                return o
        raise ValueError(f"must be one of {options}")
    if typ == "string":
        if isinstance(val, (dict, list)):
            raise ValueError("expected text")
        return str(val)
    if typ == "integer":
        if isinstance(val, bool):
            raise ValueError("expected a whole number")
        if isinstance(val, (int, float)):
            return int(round(val))
        m = re.search(r"-?\d+(\.\d+)?", str(val))
        if not m:
            raise ValueError("expected a whole number")
        return int(round(float(m.group())))
    if typ == "number":
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
        m = re.search(r"-?\d+(\.\d+)?", str(val))
        if not m:
            raise ValueError("expected a number")
        return float(m.group())
    if typ == "boolean":
        if isinstance(val, bool):
            return val
        s = str(val).lower().strip()
        if s in _TRUE:
            return True
        if s in _FALSE:
            return False
        raise ValueError("expected true or false")
    if typ == "array":
        if isinstance(val, list):
            return val
        if isinstance(val, str):
            return [x.strip() for x in val.split(",") if x.strip()]
        raise ValueError("expected a list")
    return val
