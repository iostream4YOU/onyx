"""Wires the pieces together: model, tools, policy, journal, memory, traces."""

from __future__ import annotations

from typing import Callable

import collections
import json
import re
import time

from onyx import runtime
from onyx.agent.loop import Agent, ConfirmFn, TurnResult
from onyx.config import Config, get_config
from onyx.mac.osa import frontmost_app
from onyx.safety.policy import Policy
from onyx.tools import load_all

HUMAN = {
    "replace_selected_text": "replace “{original}” with “{replacement}”",
    "gmail_send": "send Gmail to {to} with subject “{subject}” and message “{body}”",
    "send_text_message": "WhatsApp {to}: “{text}”",
    "run_shell": "run the command: {command}",
    "run_shortcut": "run the “{name}” shortcut",
    "click_element": "click “{label}”",
    "press_keys": "press {keys}",
    "move_to_trash": "move {path} to the Trash",
    "move_file": "move {source} to {destination}",
    "write_file": "write to {path}",
    "remember": "remember: {fact}",
}


def humanize(name: str, args: dict) -> str:
    """Plain-English description of an action, for confirmation prompts."""
    tpl = HUMAN.get(name)
    if tpl:
        if name == "click_element" and not args.get("label"):
            from onyx.tools.ui import _snapshot

            eid = int(args.get("element_id") or 0)
            args = {**args, "label": _snapshot[eid][2] if eid in _snapshot else f"element {eid}"}
        return tpl.format_map(collections.defaultdict(str, args))
    pretty = ", ".join(f"{k}={v!r}" for k, v in args.items())
    return f"{name.replace('_', ' ')}({pretty})"


_ATTACH_REF = re.compile(
    r"\b(pdf|document|doc|file|image|photo|picture|screenshot|scan|attach\w*|page|receipt|invoice|resume|cv|slide|this|it|"
    r"summar\w*|according)\b", re.I)


def attachment_prefetch(request: str):
    """With files attached, read the parts relevant to the question before the model starts."""
    from onyx.agent.parse import ToolCall

    store = runtime.attachments()
    if not store.docs or not (store.fresh or _ATTACH_REF.search(request)):
        return None
    store.fresh.clear()
    return ToolCall("read_attachment", {"question": request})


def live_context() -> dict:
    ctx = {"front_app": frontmost_app(), "attachments": runtime.attachments().context_line()}
    try:
        from onyx.teach.skills import skills_line

        ctx["skills"] = skills_line()
    except Exception:
        pass
    return ctx


def build_agent(confirm: ConfirmFn, cfg: Config | None = None, llm=None, lazy: bool = False,
                on_model: Callable[[str], None] | None = None, log: Callable[[str], None] = print) -> Agent:
    """lazy=True (the notch app): the model loads on first use and unloads after cfg.llm_idle_s idle seconds."""
    cfg = cfg or get_config()
    if llm is None:
        from onyx.llm.mlx_backend import MLXModel

        from pathlib import Path

        adapter = cfg.adapter if cfg.adapter and Path(cfg.adapter).exists() else None

        def make():
            return MLXModel(cfg.model, max_tokens=cfg.max_tokens, temperature=cfg.temperature, adapter_path=adapter,
                            kv_bits=cfg.kv_bits)

        if lazy and cfg.llm_idle_s > 0:
            from onyx.llm.lazy import LazyLLM

            llm = LazyLLM(make, idle_s=cfg.llm_idle_s, on_state=on_model, log=log)
        else:
            llm = make()
    return Agent(
        llm,
        load_all(),
        policy=Policy(cfg.auto_approve_changes),
        journal=runtime.journal(),
        confirm=confirm,
        describe=humanize,
        memory=runtime.memory(),
        max_steps=cfg.max_steps,
        tool_output_chars=cfg.tool_output_chars,
        history_token_budget=cfg.history_token_budget,
        context_fn=live_context,
        prefetchers=[attachment_prefetch],
    )


def write_trace(request: str, result: TurnResult, extra: dict | None = None, cfg: Config | None = None) -> None:
    cfg = cfg or get_config()
    rec = {"ts": time.time(), "request": request, "answer": result.text, **result.trace(), **(extra or {})}
    with cfg.traces_path.open("a") as f:
        f.write(json.dumps(rec) + "\n")


def load_traces(cfg: Config | None = None) -> list[dict]:
    cfg = cfg or get_config()
    if not cfg.traces_path.exists():
        return []
    out = []
    for line in cfg.traces_path.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out
