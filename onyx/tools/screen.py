"""Screen tools, backed by the live screen watcher (onyx.vision.live). No screenshots:
answers come from the continuously updated view of the screen."""

from __future__ import annotations

import re
import threading
from difflib import SequenceMatcher
from typing import Literal

from onyx.safety.journal import undo_handler
from onyx.tools.registry import Risk, ToolOutput, tool
from onyx.vision.live import PERMISSION_MSG, frontmost_app, get_watcher, has_permission, visible_windows


_idle_stop: threading.Timer | None = None
_transient = False


def _live():
    """Use the live view if it's on; otherwise read the screen on demand and stop again after 45 s idle,
    so nothing keeps running in the background."""
    global _idle_stop, _transient
    w = get_watcher()
    if not w.running:
        w.first_state.clear()
        w.start()
        _transient = True
    if _transient:
        if _idle_stop is not None:
            _idle_stop.cancel()
        _idle_stop = threading.Timer(45, _stop_transient)
        _idle_stop.daemon = True
        _idle_stop.start()
    if not w.first_state.wait(6):
        raise RuntimeError("The screen view started but hasn't read anything yet. Try again in a second.")
    return w


def _stop_transient() -> None:
    global _transient
    if _transient:
        get_watcher().stop()
        _transient = False


@tool(untrusted=True, max_output=4200)
def look_at_screen(scope: Literal["all", "front window"] = "all") -> str:
    """See the user's screen live: which apps and windows are visible right now and all the text in them.
    Use it whenever the user says "this", "here", "on my screen", "what am I looking at", "read this", "what does this error say".

    Args:
        scope: "all" for every visible window, or "front window" for only the app in front.
    """
    return _live().describe_now(scope)


def _visible_editor_text(app: str) -> str:
    """Ask the focused editor for just the characters it currently displays."""
    from onyx.mac.osa import MacError
    from onyx.tools.ui import _AS, _app_pid, _attr, is_trusted

    if not is_trusted():
        return ""
    try:
        pid, _ = _app_pid(app)
        ax = _AS()
        root = ax.AXUIElementCreateApplication(pid)
        ax.AXUIElementSetMessagingTimeout(root, 0.15)
        editor = _attr(root, "AXFocusedUIElement")
        if (editor is None or _attr(editor, "AXRole") != "AXTextArea"
                or _attr(editor, "AXSubrole") == "AXSecureTextField"):
            return ""
        visible = _attr(editor, "AXVisibleCharacterRange")
        if visible is None:
            return ""
        error, value = ax.AXUIElementCopyParameterizedAttributeValue(editor, "AXStringForRange", visible, None)
        return value[:4000] if error == 0 and isinstance(value, str) and frontmost_app() == app else ""
    except (MacError, AttributeError, TypeError):
        return ""


def _check_excerpt(excerpt: str, visible_text: str) -> str:
    """Correct OCR only when visible text has one clear near match."""
    if len(excerpt) < 12:
        return excerpt
    best = sorted(
        ((SequenceMatcher(None, excerpt, line, autojunk=False).ratio(), line)
         for line in {" ".join(s.split()) for s in visible_text.splitlines()} if line),
        reverse=True,
    )
    if best and best[0][0] >= 0.8 and (len(best) == 1 or best[0][0] - best[1][0] >= 0.08):
        return best[0][1]
    return excerpt


@tool(untrusted=True, hidden=True, max_output=300)
def screen_overview() -> str:
    """Name the foreground app and read a short excerpt from its visible window."""
    if not has_permission():
        raise PermissionError(PERMISSION_MSG)
    watcher = _live()
    state = watcher.state
    app = frontmost_app()
    if not app:
        return "I couldn't identify the front app."
    if app in watcher.private_apps:
        return f"{app} is in front. Its contents are private."
    windows = visible_windows()
    window = next((window for window in windows if window.app == app), None)
    if window is None:
        return f"{app} is in front. I couldn't find a visible window for it."
    heading = f"{app} is in front."
    if state is None or state.front_app != app or window not in state.windows:
        return heading
    from onyx.vision.layout import group_by_window

    label = window.label + (" (front window)" if state.windows[0] == window else "")
    lines = next((lines for name, lines in group_by_window(state.lines, state.windows) if name == label), [])
    readable = [" ".join(line.text.split()) for line in sorted(lines, key=lambda line: (line.y, line.x))
                if line.conf >= 0.5 and len(line.text) >= 12]
    excerpt = next((line for line in readable if re.match(r"(?:[\w.]+(?:Error|Exception)\b|error\b)", line, re.I)),
                   readable[0] if readable else "")
    if excerpt:
        excerpt = _check_excerpt(excerpt, _visible_editor_text(app))
        short = excerpt if len(excerpt) <= 140 else excerpt[:137].rsplit(" ", 1)[0] + "…"
        return f"{heading} I can read “{short}”"
    title = " ".join(window.title.split())[:120]
    if title:
        return f"{heading} Its window is titled “{title}”."
    return f"{heading} I couldn't read any text in its front window."


@tool(untrusted=True, max_output=3000)
def screen_history(minutes: float = 5) -> str:
    """What changed on the screen recently, with times: apps the user switched to and new text that appeared.
    Use for "what was that error a minute ago", "what was I just reading", "what did that message say".

    Args:
        minutes: How far back to look (up to 15).
    """
    w = get_watcher()
    if not w.running or _transient:
        return ("Screen history is off, so I don't remember what was on screen earlier. The user can turn on the "
                "live view (the eye icon) to let ONYX keep a short timeline. look_at_screen still works for right now.")
    return w.timeline(min(max(minutes, 0.5), 15))


@tool(Risk.CHANGE)
def set_screen_watching(enabled: bool) -> ToolOutput:
    """Turn live screen watching on or off, e.g. when the user says "stop looking at my screen".

    Args:
        enabled: true to watch the screen, false to stop.
    """
    global _transient
    w = get_watcher()
    before = w.running and not _transient
    _transient = False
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
