"""Universal app control through the macOS Accessibility tree.

Instead of screenshots and pixel guessing, Onyx reads the real UI structure
(buttons, fields, labels) of any app, as a numbered list a small model can act
on reliably. Clicking something labelled Send, Delete, Buy, Pay and so on is
escalated to DANGER and needs confirmation.
"""

from __future__ import annotations

import re
import time
from typing import Any

from onyx.mac.osa import MacError, find_running, frontmost_app, running_apps
from onyx.tools.registry import Risk, tool

INTERESTING = {
    "AXButton": "button", "AXTextField": "text field", "AXTextArea": "text area", "AXSearchField": "search field",
    "AXStaticText": "text", "AXLink": "link", "AXCheckBox": "checkbox", "AXRadioButton": "radio",
    "AXPopUpButton": "popup", "AXMenuButton": "menu button", "AXComboBox": "combo box", "AXTab": "tab",
    "AXMenuItem": "menu item", "AXCell": "cell", "AXSlider": "slider", "AXHeading": "heading",
    "AXDisclosureTriangle": "disclosure", "AXSwitch": "switch",
}
CLICKABLE = {"AXButton", "AXLink", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXTab",
             "AXMenuItem", "AXCell", "AXDisclosureTriangle", "AXSwitch", "AXStaticText"}
RISKY = re.compile(
    r"\b(send|delete|remove|erase|buy|purchase|pay|order|checkout|submit|post|publish|confirm|transfer|"
    r"sign out|log ?out|unsubscribe|empty|format|reset|install|allow|agree|accept|share)\b",
    re.I,
)

_snapshot: dict[int, tuple[Any, str, str]] = {}  # id -> (element, role, label)


def _AS():
    import ApplicationServices as AS

    return AS


def is_trusted(prompt: bool = False) -> bool:
    AS = _AS()
    try:
        return bool(AS.AXIsProcessTrustedWithOptions({AS.kAXTrustedCheckOptionPrompt: prompt}))
    except Exception:
        return bool(AS.AXIsProcessTrusted())


def _need_access() -> None:
    if not is_trusted():
        raise PermissionError(
            "Onyx needs Accessibility access to see and click in apps. Turn it on in System Settings > "
            "Privacy & Security > Accessibility for the app you run Onyx from, then try again."
        )


def _attr(el, name):
    err, val = _AS().AXUIElementCopyAttributeValue(el, name, None)
    return val if err == 0 else None


def _label(el, role: str) -> str:
    for key in ("AXTitle", "AXDescription", "AXValue", "AXPlaceholderValue", "AXHelp"):
        v = _attr(el, key)
        if isinstance(v, str) and v.strip():
            return " ".join(v.split())[:90]
    return ""


def _app_pid(app: str) -> tuple[int, str]:
    if app:
        a = find_running(app)
        if a is None:
            for r in running_apps():
                if app.lower() in str(r.localizedName() or "").lower():
                    a = r
                    break
        if a is None:
            raise MacError(f"{app} isn't running.")
        return int(a.processIdentifier()), str(a.localizedName())
    from AppKit import NSWorkspace

    a = NSWorkspace.sharedWorkspace().frontmostApplication()
    return int(a.processIdentifier()), str(a.localizedName())


@tool(untrusted=True)
def read_screen(app: str = "", max_items: int = 120) -> str:
    """List the clickable buttons and text fields in an app's window with numbers, so you can click_element or type_text.
    To simply see or read what's on screen, use look_at_screen instead.

    Args:
        app: App to read. Leave empty for the frontmost app.
        max_items: Maximum elements to list.
    """
    _need_access()
    AS = _AS()
    pid, name = _app_pid(app)
    root = AS.AXUIElementCreateApplication(pid)
    win = _attr(root, "AXFocusedWindow") or ((_attr(root, "AXWindows") or [None])[0])
    if win is None:
        raise MacError(f"{name} has no open window.")
    _snapshot.clear()
    lines = [f"{name} - {_label(win, 'AXWindow') or 'window'}"]
    stack: list[tuple[Any, int]] = [(win, 0)]
    seen = 0
    while stack and len(_snapshot) < max_items and seen < 4000:
        el, depth = stack.pop()
        seen += 1
        role = _attr(el, "AXRole") or ""
        if role in INTERESTING:
            label = _label(el, role)
            if label or role in ("AXTextField", "AXTextArea", "AXSearchField"):
                if not (role == "AXStaticText" and len(label) < 2):
                    i = len(_snapshot) + 1
                    _snapshot[i] = (el, role, label)
                    lines.append(f"[{i}] {INTERESTING[role]}: {label or '(empty)'}")
        if depth < 25:
            kids = _attr(el, "AXChildren") or []
            stack.extend((k, depth + 1) for k in reversed(list(kids)))
    if len(lines) == 1:
        lines.append("(no readable elements; the app may not support Accessibility)")
    return "\n".join(lines)


def _find(element_id: int, label: str):
    if element_id and element_id in _snapshot:
        return _snapshot[element_id]
    if label:
        lab = label.lower()
        exact = [v for v in _snapshot.values() if v[2].lower() == lab]
        part = [v for v in _snapshot.values() if lab in v[2].lower()]
        for cands in (exact, part):
            click = [c for c in cands if c[1] in CLICKABLE]
            if click or cands:
                return (click or cands)[0]
    raise MacError("I can't find that element. Call read_screen first and use one of its numbers.")


def _click_risk(args: dict) -> Risk:
    label = str(args.get("label", ""))
    eid = int(args.get("element_id") or 0)
    if eid in _snapshot:
        label += " " + _snapshot[eid][2]
    return Risk.DANGER if RISKY.search(label) else Risk.CHANGE


@tool(Risk.CHANGE, risk_fn=_click_risk)
def click_element(element_id: int = 0, label: str = "") -> str:
    """Click a button, link, tab or checkbox found by read_screen.

    Args:
        element_id: Number from read_screen, e.g. 12.
        label: Or the element's visible label, e.g. "Downloads".
    """
    _need_access()
    AS = _AS()
    el, role, lab = _find(element_id, label)
    err = AS.AXUIElementPerformAction(el, "AXPress")
    if err != 0:
        # Some elements only respond to a real mouse click at their centre.
        pos, size = _attr(el, "AXPosition"), _attr(el, "AXSize")
        if pos is None or size is None:
            raise MacError(f"Couldn't click '{lab}' (error {err}).")
        _mouse_click(pos, size)
    return f"Clicked {INTERESTING.get(role, role)} '{lab}'."


def _mouse_click(pos, size) -> None:
    import Quartz as Q

    AS = _AS()
    p, s = AS.AXValueGetValue(pos, AS.kAXValueCGPointType, None)[1], AS.AXValueGetValue(size, AS.kAXValueCGSizeType, None)[1]
    pt = (p.x + s.width / 2, p.y + s.height / 2)
    for kind in (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, kind, pt, Q.kCGMouseButtonLeft))
        time.sleep(0.05)


@tool(Risk.CHANGE)
def type_text(text: str, element_id: int = 0) -> str:
    """Type text into the focused field, or into a text field from read_screen.

    Args:
        text: What to type.
        element_id: Optional text field number from read_screen to focus first.
    """
    _need_access()
    AS = _AS()
    if element_id:
        el, role, lab = _find(element_id, "")
        AS.AXUIElementSetAttributeValue(el, "AXFocused", True)
        if AS.AXUIElementSetAttributeValue(el, "AXValue", text) == 0:
            return f"Entered text into '{lab or 'the field'}'."
    _type_unicode(text)
    return f"Typed {len(text)} characters."


def _type_unicode(text: str) -> None:
    """Type any text (accents, emoji, newlines) as keyboard events, a few characters per event."""
    import Quartz as Q

    for i in range(0, len(text), 16):
        chunk = text[i : i + 16]
        for down in (True, False):
            ev = Q.CGEventCreateKeyboardEvent(None, 0, down)
            Q.CGEventKeyboardSetUnicodeString(ev, len(chunk), chunk)
            Q.CGEventPost(Q.kCGHIDEventTap, ev)
        time.sleep(0.012)


TERMINALS = {"Terminal", "iTerm2", "iTerm", "Warp", "Ghostty", "kitty", "Alacritty", "WezTerm", "Hyper"}


def _type_risk(args: dict) -> Risk:
    # A newline typed into a terminal runs a command, so typing there always needs approval.
    from onyx.tools.apps import resolve_app

    try:
        name, _ = resolve_app(str(args.get("app", "")))
    except Exception:
        return Risk.CHANGE
    return Risk.DANGER if name in TERMINALS else Risk.CHANGE


def _wait_front(app: str, timeout: float) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if frontmost_app() == app:
            return True
        time.sleep(0.1)
    return False


@tool(Risk.CHANGE, risk_fn=_type_risk)
def type_into_app(app: str, text: str, new_document: bool = False) -> str:
    """Open an app (or bring it to the front) and type text into it, e.g. "open TextEdit and type hello".
    ONYX checks that the app is really in front before typing, so text never lands in the wrong window.
    For Apple Notes, use write_note instead.

    Args:
        app: The app to type into, e.g. "TextEdit", "Pages", "Slack".
        text: Exactly what to type, word for word as the user said it.
        new_document: true to start a new document or window first (Cmd+N), e.g. "type this in a new TextEdit document".
    """
    import subprocess

    from onyx.tools.apps import resolve_app

    _need_access()
    name, path = resolve_app(app)
    subprocess.run(["open", "-a", path], check=True, capture_output=True, timeout=20)
    if not _wait_front(name, 6):
        raise MacError(f"{name} didn't come to the front, so I didn't type anything.")
    time.sleep(0.5)  # let its window take keyboard focus
    if new_document:
        press_keys("cmd+n")
        time.sleep(0.8)
    if frontmost_app() != name:  # never type into whatever happens to be in front
        raise MacError(f"{name} lost focus before I could type, so I stopped.")
    _type_unicode(text.rstrip("\n"))
    return f"Typed {len(text)} characters into {name}."


@tool(untrusted=True)
def get_selected_text() -> str:
    """Get the text the user has selected (highlighted) in the front app, for "search this", "translate this", "summarize this"."""
    import subprocess

    _need_access()
    AS = _AS()
    focused = _attr(AS.AXUIElementCreateSystemWide(), "AXFocusedUIElement")
    selected = _attr(focused, "AXSelectedText") if focused is not None else None
    if isinstance(selected, str) and selected.strip():
        return selected
    # Many apps (browsers, Electron) don't expose the selection: copy it and restore the clipboard.
    before = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
    press_keys("cmd+c")
    time.sleep(0.2)
    after = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
    if before:
        subprocess.run(["pbcopy"], input=before, text=True)
    if after and after != before:
        return after.strip()
    return "Nothing is selected in the front app."


KEYCODES = {
    "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51, "escape": 53, "esc": 53,
    "left": 123, "right": 124, "down": 125, "up": 126, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96,
    # US ANSI virtual key codes
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12,
    "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
    "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34,
    "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46,
    ".": 47, "`": 50,
}


def _keys_risk(args: dict) -> Risk:
    keys = str(args.get("keys", "")).lower().replace(" ", "")
    return Risk.DANGER if keys in ("return", "enter", "cmd+return", "cmd+enter", "cmd+delete", "cmd+backspace") else Risk.CHANGE


@tool(Risk.CHANGE, risk_fn=_keys_risk)
def press_keys(keys: str) -> str:
    """Press a key or shortcut, e.g. "cmd+t", "cmd+shift+n", "escape", "down".

    Args:
        keys: Modifiers (cmd, shift, option, ctrl) and one key, joined by +.
    """
    _need_access()
    import Quartz as Q

    parts = [p.strip().lower() for p in keys.split("+") if p.strip()]
    flags = 0
    mods = {"cmd": Q.kCGEventFlagMaskCommand, "command": Q.kCGEventFlagMaskCommand, "shift": Q.kCGEventFlagMaskShift,
            "option": Q.kCGEventFlagMaskAlternate, "alt": Q.kCGEventFlagMaskAlternate, "ctrl": Q.kCGEventFlagMaskControl,
            "control": Q.kCGEventFlagMaskControl}
    key = None
    for p in parts:
        if p in mods:
            flags |= mods[p]
        else:
            key = p
    if key is None or key not in KEYCODES:
        raise ValueError(f"I don't know the key '{key}'.")
    for down in (True, False):
        ev = Q.CGEventCreateKeyboardEvent(None, KEYCODES[key], down)
        Q.CGEventSetFlags(ev, flags)
        Q.CGEventPost(Q.kCGHIDEventTap, ev)
        time.sleep(0.02)
    return f"Pressed {keys}."


_ = frontmost_app


@tool(Risk.READ, untrusted=True, hidden=True)
def read_pointed_item() -> str:
    """Identify the accessible item directly beneath the mouse pointer and read its label."""
    _need_access()
    import Quartz

    point = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    AS = _AS()
    err, element = AS.AXUIElementCopyElementAtPosition(AS.AXUIElementCreateSystemWide(), point.x, point.y, None)
    if err or element is None:
        return "No accessible item found under the pointer."
    for _ in range(3):
        role = str(_attr(element, "AXRole") or "")
        if role in ("AXSecureTextField",) or _attr(element, "AXSubrole") == "AXSecureTextField":
            return "The pointer is over a secure text field."
        label = _label(element, role)
        if label:
            return f"{INTERESTING.get(role, role)}: {label}"
        element = _attr(element, "AXParent")
        if element is None:
            break
    return "The pointed item has no accessible label."


@tool(Risk.DANGER, hidden=True)
def replace_selected_text(original: str, replacement: str) -> str:
    """Replace highlighted editable text after confirming. Pass the exact text returned by get_selected_text."""
    _need_access()
    AS = _AS()
    element = _attr(AS.AXUIElementCreateSystemWide(), "AXFocusedUIElement")
    if element is None or not original.strip() or _attr(element, "AXSelectedText") != original:
        raise MacError("The selection changed or this app doesn't expose it. Select the text again.")
    if _attr(element, "AXSubrole") == "AXSecureTextField":
        raise MacError("This is a secure field.")
    err = AS.AXUIElementSetAttributeValue(element, "AXSelectedText", replacement)
    if err:
        raise MacError("This app doesn't allow direct editing of the selected text.")
    return "Replaced the selected text."
