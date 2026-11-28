"""Apple Shortcuts: thousands of app actions for free. Running an unknown
shortcut is DANGER (it could send messages or delete things) unless the user
has listed it in ONYX_TRUSTED_SHORTCUTS."""

from __future__ import annotations

import subprocess

from onyx.config import get_config
from onyx.tools.registry import Risk, tool


def _risk(args: dict) -> Risk:
    trusted = {s.lower() for s in get_config().trusted_shortcuts}
    return Risk.CHANGE if str(args.get("name", "")).lower() in trusted else Risk.DANGER


@tool()
def list_shortcuts() -> str:
    """List the user's Apple Shortcuts by name."""
    out = subprocess.run(["shortcuts", "list"], capture_output=True, text=True, timeout=15).stdout.strip()
    return out or "No shortcuts found."


@tool(Risk.CHANGE, risk_fn=_risk, untrusted=True)
def run_shortcut(name: str, input_text: str = "") -> str:
    """Run one of the user's Apple Shortcuts by its exact name.

    Args:
        name: Shortcut name as shown by list_shortcuts.
        input_text: Optional text passed to the shortcut as input.
    """
    cmd = ["shortcuts", "run", name]
    p = subprocess.run(cmd, input=input_text or None, capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip() or f"Shortcut '{name}' failed")
    return p.stdout.strip() or f"Ran the '{name}' shortcut."
