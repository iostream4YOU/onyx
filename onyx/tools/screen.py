"""Screen tools, backed by the live screen watcher (onyx.vision.live). No screenshots:
answers come from the continuously updated view of the screen."""

from __future__ import annotations

from typing import Literal

from onyx.safety.journal import undo_handler
from onyx.tools.registry import Risk, ToolOutput, tool
from onyx.vision.live import get_watcher


def _live():
    w = get_watcher()
    w.ensure_running()
    if not w.first_state.wait(5):
        raise RuntimeError("The live screen view started but hasn't read anything yet. Try again in a second.")
    return w


@tool(untrusted=True, max_output=4200)
def look_at_screen(scope: Literal["all", "front window"] = "all") -> str:
    """See the user's screen live: which apps and windows are visible right now and all the text in them.
    Use it whenever the user says "this", "here", "on my screen", "what am I looking at", "read this", "what does this error say".

    Args:
        scope: "all" for every visible window, or "front window" for only the app in front.
    """
    return _live().describe_now(scope)


@tool(untrusted=True, max_output=3000)
def screen_history(minutes: float = 5) -> str:
    """What changed on the screen recently, with times: apps the user switched to and new text that appeared.
    Use for "what was that error a minute ago", "what was I just reading", "what did that message say".

    Args:
        minutes: How far back to look (up to 15).
    """
    return _live().timeline(min(max(minutes, 0.5), 15))


@tool(Risk.CHANGE)
def set_screen_watching(enabled: bool) -> ToolOutput:
    """Turn live screen watching on or off, e.g. when the user says "stop looking at my screen".

    Args:
        enabled: true to watch the screen, false to stop.
    """
    w = get_watcher()
    before = w.running
    if enabled:
        w.ensure_running()
    else:
        w.stop()
    msg = "I can see your screen again." if enabled else "I've stopped looking at your screen."
    return ToolOutput(msg, undo={"kind": "screen_watch", "enabled": before}, summary=f"Screen watching {'on' if enabled else 'off'}")


@undo_handler("screen_watch")
def _undo_watch(r: dict) -> str:
    w = get_watcher()
    if r["enabled"]:
        w.ensure_running()
        return "Watching the screen again."
    w.stop()
    return "Stopped watching the screen."
