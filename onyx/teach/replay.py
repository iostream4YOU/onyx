"""Replay a skill: find each control again by role and label, act, verify, continue.

No blind coordinate clicks: if a control can't be found (the app changed, a
dialog is in the way), replay stops and says exactly which step failed.
"""

from __future__ import annotations

import subprocess
import time

from onyx.mac.osa import MacError, frontmost_app
from onyx.teach.skills import Skill
from onyx.tools.ui import RISKY, _AS, _attr, _label, _type_unicode, _wait_front, press_keys


def _find(app: str, role: str, label: str, timeout: float = 4.0):
    """Search the app's windows for a control with this label (exact, then contains)."""
    from onyx.mac.osa import find_running

    end = time.time() + timeout
    want = label.lower()
    while time.time() < end:
        running = find_running(app)
        if running is not None:
            root = _AS().AXUIElementCreateApplication(int(running.processIdentifier()))
            windows = list(_attr(root, "AXWindows") or [])
            menubar = _attr(root, "AXMenuBar")
            exact, partial = None, None
            stack = [(w, 0) for w in windows] + ([(menubar, 0)] if menubar is not None else [])
            seen = 0
            while stack and seen < 6000:
                el, depth = stack.pop()
                seen += 1
                r = _attr(el, "AXRole") or ""
                lab = _label(el, r).lower()
                if lab and (not role or r == role or role == "AXStaticText"):
                    if lab == want:
                        exact = el
                        break
                    if partial is None and want in lab:
                        partial = el
                if depth < 30:
                    stack.extend((k, depth + 1) for k in (_attr(el, "AXChildren") or []))
            if exact is not None or partial is not None:
                return exact or partial
        time.sleep(0.25)
    return None


def run(skill: Skill, values: dict[str, str]) -> str:
    from onyx.tools.apps import resolve_app

    done = 0
    for i, st in enumerate(skill.steps, 1):
        a = st["action"]
        if a == "open_app":
            name, path = resolve_app(st["app"])
            subprocess.run(["open", "-a", path], check=True, capture_output=True, timeout=20)
            if not _wait_front(name, 6):
                raise MacError(f"Step {i}: {name} didn't come to the front.")
            time.sleep(0.6)
        elif a == "click":
            el = _find(st["app"], st.get("role", ""), st["label"])
            if el is None:
                raise MacError(f"Step {i}: I couldn't find “{st['label']}” in {st['app']}, so I stopped after {done} steps.")
            if _AS().AXUIElementPerformAction(el, "AXPress") != 0:
                _AS().AXUIElementSetAttributeValue(el, "AXFocused", True)
            time.sleep(0.5)
        elif a == "type":
            text = values.get(st["param"], skill.params.get(st["param"], ""))
            _type_unicode(text)
            time.sleep(0.3)
        elif a == "keys":
            press_keys(st["keys"])
            time.sleep(0.5)
        elif a == "pause":
            return f"Did {done} steps, then stopped where you typed a password; finish that part yourself."
        done += 1
    return f"Done: ran “{skill.name}” ({done} steps) in {frontmost_app() or 'the app'}."


def risky(skill: Skill) -> bool:
    """Skills that click Send/Delete/Pay… or press Return need the user's approval to run."""
    for st in skill.steps:
        if st["action"] == "click" and RISKY.search(st.get("label", "")):
            return True
        if st["action"] == "keys" and st["keys"] in ("return", "cmd+return", "cmd+delete"):
            return True
    return False
