"""Watch the user do a task: clicks become "click this labelled control", typing
becomes text, shortcuts become key presses.

A listen-only macOS event tap sees clicks and key presses system-wide (it can't
block or change them). For every click we ask the Accessibility tree which
control is under the pointer, so the skill stores "the Export button in Pages",
not screen coordinates that break when a window moves.

Privacy: keys typed into password fields (AXSecureTextField) or password-manager
apps are never recorded, and nothing is recorded outside a teach session.
"""

from __future__ import annotations

import threading
import time

from onyx.tools.ui import KEYCODES, _AS, _attr, _label

PRIVATE_APPS = {"1Password", "1Password 7", "Bitwarden", "Keychain Access", "Passwords", "Dashlane", "LastPass", "KeePassXC"}
OWN_APPS = {"Onyx", "ONYX"}
SPECIAL = {v: k for k, v in KEYCODES.items() if k in {"return", "tab", "escape", "delete", "left", "right", "up", "down", "space"}}


def _app_of(el) -> str:
    from AppKit import NSRunningApplication

    try:
        err, pid = _AS().AXUIElementGetPid(el, None)
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if err == 0 else None
        return str(app.localizedName()) if app else ""
    except Exception:
        return ""


def _focused_is_secret() -> bool:
    focused = _attr(_AS().AXUIElementCreateSystemWide(), "AXFocusedUIElement")
    if focused is None:
        return False
    return (_attr(focused, "AXSubrole") or "") == "AXSecureTextField" or (_attr(focused, "AXRole") or "") == "AXSecureTextField"


class Recorder:
    def __init__(self, on_step=None) -> None:
        self.steps: list[dict] = []
        self.on_step = on_step or (lambda steps: None)
        self._loop = None
        self._thread: threading.Thread | None = None
        self._tap = None
        self._last_app = ""
        self.started_at = 0.0

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        from onyx.tools.ui import is_trusted

        if not is_trusted():
            is_trusted(prompt=True)
            raise PermissionError("Teach mode needs Accessibility access for ONYX (Privacy & Security > Accessibility).")
        self.steps.clear()
        self.started_at = time.time()
        ready = threading.Event()
        err: dict = {}
        self._thread = threading.Thread(target=self._run, args=(ready, err), daemon=True, name="onyx-teach")
        self._thread.start()
        ready.wait(5)
        if err.get("message"):
            raise PermissionError(err["message"])

    def _run(self, ready: threading.Event, err: dict) -> None:
        import Quartz

        mask = Quartz.CGEventMaskBit(Quartz.kCGEventLeftMouseDown) | Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown)
        self._tap = Quartz.CGEventTapCreate(Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
                                            Quartz.kCGEventTapOptionListenOnly, mask, self._callback, None)
        if self._tap is None:
            err["message"] = ("macOS didn't allow ONYX to watch input. Turn on ONYX in Privacy & Security > "
                              "Input Monitoring and Accessibility, then try again.")
            ready.set()
            return
        source = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        self._loop = Quartz.CFRunLoopGetCurrent()
        Quartz.CFRunLoopAddSource(self._loop, source, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(self._tap, True)
        ready.set()
        Quartz.CFRunLoopRun()

    def stop(self) -> list[dict]:
        import Quartz

        if self._loop is not None:
            Quartz.CFRunLoopStop(self._loop)
        if self._thread:
            self._thread.join(2)
        self._thread = self._loop = self._tap = None
        return list(self.steps)

    # ------------------------------------------------------------------ events

    def _add(self, step: dict) -> None:
        app = step.get("app", "")
        if app and app != self._last_app and step["action"] != "open_app":
            self.steps.append({"action": "open_app", "app": app})
            self._last_app = app
        self.steps.append(step)
        self.on_step(self.steps)

    def _callback(self, proxy, etype, event, refcon):
        import Quartz

        try:
            if etype in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
                Quartz.CGEventTapEnable(self._tap, True)
            elif etype == Quartz.kCGEventLeftMouseDown:
                self._on_click(Quartz.CGEventGetLocation(event))
            elif etype == Quartz.kCGEventKeyDown:
                self._on_key(event)
        except Exception:
            pass  # never break the user's input
        return event

    def _on_click(self, loc) -> None:
        AS = _AS()
        err, el = AS.AXUIElementCopyElementAtPosition(AS.AXUIElementCreateSystemWide(), float(loc.x), float(loc.y), None)
        if err != 0 or el is None:
            return
        app = _app_of(el)
        if not app or app in OWN_APPS or app in PRIVATE_APPS:
            return
        role = _attr(el, "AXRole") or ""
        label = _label(el, role)
        if not label:  # clicked on static text inside a button: use the parent's label
            parent = _attr(el, "AXParent")
            if parent is not None:
                prole = _attr(parent, "AXRole") or ""
                plabel = _label(parent, prole)
                if plabel:
                    role, label = prole, plabel
        self._add({"action": "click", "app": app, "role": role, "label": label})

    def _on_key(self, event) -> None:
        import Quartz
        from onyx.mac.osa import frontmost_app

        app = frontmost_app()
        if app in OWN_APPS or app in PRIVATE_APPS:
            return
        flags = Quartz.CGEventGetFlags(event)
        code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
        mods = [n for n, m in (("cmd", Quartz.kCGEventFlagMaskCommand), ("ctrl", Quartz.kCGEventFlagMaskControl),
                               ("option", Quartz.kCGEventFlagMaskAlternate)) if flags & m]
        name = SPECIAL.get(code) or next((k for k, v in KEYCODES.items() if v == code and len(k) == 1), None)
        if mods and name:
            if "shift" not in mods and flags & Quartz.kCGEventFlagMaskShift:
                mods.append("shift")
            self._add({"action": "keys", "keys": "+".join(mods + [name]), "app": app})
            return
        if code in SPECIAL and SPECIAL[code] not in ("space",):
            self._add({"action": "keys", "keys": SPECIAL[code], "app": app})
            return
        if _focused_is_secret():
            if not self.steps or self.steps[-1].get("action") != "secret":
                self._add({"action": "secret", "app": app})
            return
        length, chars = Quartz.CGEventKeyboardGetUnicodeString(event, 8, None, None)
        text = (chars or "")[:length]
        if not text:
            return
        if self.steps and self.steps[-1].get("action") == "type" and self.steps[-1].get("app") == app:
            self.steps[-1]["text"] += text
            self.on_step(self.steps)
        else:
            self._add({"action": "type", "text": text, "app": app})
