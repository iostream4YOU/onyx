"""System status and controls: volume, dark mode, clipboard, screenshots,
notifications, timers, and a safe calculator."""

from __future__ import annotations

import ast
import datetime as dt
import math
import operator
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from onyx.mac.osa import applescript, q, run
from onyx.safety.journal import undo_handler
from onyx.tools.registry import Risk, ToolOutput, tool


def _volume() -> int:
    return int(applescript("output volume of (get volume settings)"))


def _dark_mode() -> bool:
    p = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True, text=True)
    return p.stdout.strip().lower() == "dark"


def _battery() -> str:
    out = run(["pmset", "-g", "batt"])
    m = re.search(r"(\d+)%;\s*([^;]+);", out)
    if not m:
        return "no battery"
    state = m.group(2).strip()
    left = re.search(r"(\d+:\d+) remaining", out)
    extra = f", {left.group(1)} left" if left and state == "discharging" else ""
    return f"{m.group(1)}% ({state}{extra})"


@tool()
def get_system_status() -> str:
    """Get battery level, volume, screen brightness, dark mode, free disk space and the current time."""
    parts = []
    try:
        parts.append(f"Battery {_battery()}")
    except Exception:
        pass
    try:
        parts.append(f"Volume {_volume()}%")
    except Exception:
        pass
    try:
        from onyx.tools.display import brightness

        parts.append(f"Brightness {brightness()}%")
    except Exception:
        pass
    parts.append(f"Dark mode {'on' if _dark_mode() else 'off'}")
    du = shutil.disk_usage(Path.home())
    parts.append(f"{du.free / 1e9:.0f} GB free of {du.total / 1e9:.0f} GB")
    parts.append(dt.datetime.now().strftime("Time %H:%M, %A %d %B %Y"))
    return ". ".join(parts)


@tool(Risk.CHANGE)
def set_volume(level: int) -> ToolOutput:
    """Set the output volume. 0 mutes.

    Args:
        level: Volume from 0 to 100.
    """
    level = max(0, min(100, level))
    before = _volume()
    applescript(f"set volume output volume {level}")
    if level > 0:
        applescript("set volume without output muted")
    return ToolOutput(f"Volume set to {level}%.", undo={"kind": "set_volume", "level": before}, summary=f"Volume {before}->{level}")


@undo_handler("set_volume")
def _undo_volume(r: dict) -> str:
    applescript(f"set volume output volume {int(r['level'])}")
    return f"Volume back to {r['level']}%."


@tool(Risk.CHANGE)
def set_dark_mode(enabled: bool) -> ToolOutput:
    """Turn dark mode on or off.

    Args:
        enabled: true for dark mode, false for light mode.
    """
    before = _dark_mode()
    applescript(
        f'tell application "System Events" to tell appearance preferences to set dark mode to {str(enabled).lower()}'
    )
    return ToolOutput(
        f"Dark mode is {'on' if enabled else 'off'}.",
        undo={"kind": "set_dark_mode", "enabled": before},
        summary=f"Dark mode {'on' if enabled else 'off'}",
    )


@undo_handler("set_dark_mode")
def _undo_dark(r: dict) -> str:
    applescript(
        f'tell application "System Events" to tell appearance preferences to set dark mode to {str(r["enabled"]).lower()}'
    )
    return f"Dark mode is {'on' if r['enabled'] else 'off'} again."


@tool()
def show_notification(message: str, title: str = "Onyx") -> str:
    """Show a macOS notification banner.

    Args:
        message: Text of the notification.
        title: Bold title line.
    """
    applescript(f"display notification {q(message)} with title {q(title)}")
    return "Notification shown."


@tool(untrusted=True)
def get_clipboard() -> str:
    """Read the text currently on the clipboard."""
    text = run(["pbpaste"])
    return text if text else "The clipboard is empty or holds non-text content."


@tool(Risk.CHANGE)
def set_clipboard(text: str) -> ToolOutput:
    """Copy text to the clipboard.

    Args:
        text: The text to copy.
    """
    before = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
    subprocess.run(["pbcopy"], input=text, text=True, check=True)
    return ToolOutput("Copied to the clipboard.", undo={"kind": "set_clipboard", "text": before}, summary="Set clipboard")


@undo_handler("set_clipboard")
def _undo_clip(r: dict) -> str:
    subprocess.run(["pbcopy"], input=r["text"], text=True, check=True)
    return "Clipboard restored."


@tool(Risk.CHANGE)
def take_screenshot(window_only: bool = False) -> ToolOutput:
    """Take a screenshot and save it to the Desktop.

    Args:
        window_only: true to capture only the front window instead of the whole screen.
    """
    path = Path.home() / "Desktop" / f"Onyx Screenshot {dt.datetime.now():%Y-%m-%d at %H.%M.%S}.png"
    cmd = ["screencapture", "-x"] + (["-o", "-l", _front_window_id()] if window_only else []) + [str(path)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=15)
    if not path.exists():
        raise RuntimeError("Screenshot failed. Onyx may need Screen Recording permission in System Settings.")
    return ToolOutput(f"Saved screenshot to {path}.", undo={"kind": "trash_created", "path": str(path)}, summary="Screenshot")


def _front_window_id() -> str:
    from Quartz import CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListOptionOnScreenOnly

    from onyx.mac.osa import frontmost_app

    front = frontmost_app()
    for w in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID):
        if w.get("kCGWindowOwnerName") == front and w.get("kCGWindowLayer") == 0:
            return str(w["kCGWindowNumber"])
    raise RuntimeError("No front window to capture.")


# ---------------------------------------------------------------- timers

_TIMERS: dict[str, threading.Timer] = {}


def _ring(label: str) -> None:
    try:
        applescript(f"display notification {q(label + ' is done')} with title \"Onyx timer\" sound name \"Glass\"")
    except Exception:
        pass
    subprocess.Popen(["say", f"{label} is done"])


@tool(Risk.CHANGE)
def set_timer(minutes: float, label: str = "Your timer") -> ToolOutput:
    """Start a countdown timer that notifies and speaks when it ends (while Onyx is running).

    Args:
        minutes: Length in minutes. Use 0.5 for 30 seconds.
        label: What the timer is for, e.g. "Tea".
    """
    if minutes <= 0 or minutes > 24 * 60:
        raise ValueError("timer must be between a few seconds and 24 hours")
    tid = uuid.uuid4().hex[:8]
    t = threading.Timer(minutes * 60, _ring, args=(label,))
    t.daemon = True
    t.start()
    _TIMERS[tid] = t
    ends = dt.datetime.now() + dt.timedelta(minutes=minutes)
    return ToolOutput(
        f"Timer '{label}' set for {minutes:g} minutes, ending at {ends:%H:%M}.",
        undo={"kind": "cancel_timer", "id": tid},
        summary=f"Timer {minutes:g} min",
    )


@undo_handler("cancel_timer")
def _undo_timer(r: dict) -> str:
    t = _TIMERS.pop(r["id"], None)
    if t is None:
        return "That timer is already gone."
    t.cancel()
    return "Timer cancelled."


# ---------------------------------------------------------------- calculator

_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}
_FUNCS = {
    "sqrt": math.sqrt, "abs": abs, "round": round, "log": math.log, "log10": math.log10, "exp": math.exp,
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "floor": math.floor, "ceil": math.ceil,
    "min": min, "max": max,
}
_CONSTS = {"pi": math.pi, "e": math.e}


def safe_eval(expr: str) -> float:
    expr = expr.replace("^", "**").replace("×", "*").replace("÷", "/").replace(",", "")
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*", r"(\1/100)*", expr)
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            if isinstance(n.op, ast.Pow) and abs(ev(n.right)) > 1000:
                raise ValueError("exponent too large")
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS:
            return _FUNCS[n.func.id](*[ev(a) for a in n.args])
        if isinstance(n, ast.Name) and n.id in _CONSTS:
            return _CONSTS[n.id]
        raise ValueError("unsupported expression")

    return ev(ast.parse(expr, mode="eval"))


@tool()
def calculate(expression: str) -> str:
    """Evaluate arithmetic exactly. Use this instead of doing math in your head.

    Args:
        expression: Math like "18% of 2450", "(3.5*12)/7" or "sqrt(2)".
    """
    val = safe_eval(expression)
    if isinstance(val, float):
        val = round(val, 10)
        if val.is_integer():
            val = int(val)
    return f"{expression} = {val}"


_ = time  # keep import for callers that monkeypatch time in tests
