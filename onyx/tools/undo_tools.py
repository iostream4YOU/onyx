"""Lets the user say "undo that"."""

from __future__ import annotations

from onyx import runtime
from onyx.tools.registry import Risk, tool


@tool(Risk.CHANGE)
def undo_last_action() -> str:
    """Reverse the most recent change Onyx made (file moves, events, reminders, volume, apps and more)."""
    return runtime.journal().undo_last()
