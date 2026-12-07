"""AppleScript and small macOS helpers, with permission errors turned into fixes."""

from __future__ import annotations

import subprocess


class MacError(RuntimeError):
    pass


_HINTS = [
    ("-1743", "macOS blocked Onyx from controlling that app. Allow it in System Settings > Privacy & Security > Automation."),
    ("not allowed to send keystrokes", "Onyx needs Accessibility access. Allow it in System Settings > Privacy & Security > Accessibility."),
    ("assistive access", "Onyx needs Accessibility access. Allow it in System Settings > Privacy & Security > Accessibility."),
    ("-25211", "Onyx needs Accessibility access. Allow it in System Settings > Privacy & Security > Accessibility."),
    ("-600", "That app isn't running."),
    ("-1728", "That app doesn't have what I was looking for (no window or item)."),
]


def _explain(err: str) -> str:
    for needle, hint in _HINTS:
        if needle in err:
            return hint
    return err.strip().splitlines()[-1] if err.strip() else "AppleScript failed"


def applescript(script: str, timeout: float = 15) -> str:
    try:
        p = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise MacError("That took too long. macOS may be waiting for a permission prompt.") from e
    if p.returncode != 0:
        raise MacError(_explain(p.stderr))
    return p.stdout.strip()


def q(s: str) -> str:
    """Quote a Python string as an AppleScript string literal."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def run(cmd: list[str], timeout: float = 15) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise MacError(f"{cmd[0]} timed out") from e
    if p.returncode != 0:
        raise MacError((p.stderr or p.stdout).strip() or f"{cmd[0]} failed")
    return p.stdout.strip()


def frontmost_app() -> str:
    try:
        from AppKit import NSWorkspace

        _refresh_workspace()
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        return str(app.localizedName()) if app else ""
    except Exception:
        return ""


def front_window_title() -> str:
    """Title of the frontmost app's focused window ("Inbox (3) - you@gmail.com - Gmail"), or "".
    Reads it through Accessibility, which ONYX already has; takes a few milliseconds."""
    try:
        import ApplicationServices as AS
        from AppKit import NSWorkspace

        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        if not app:
            return ""
        root = AS.AXUIElementCreateApplication(app.processIdentifier())
        err, win = AS.AXUIElementCopyAttributeValue(root, "AXFocusedWindow", None)
        if err != 0 or win is None:
            return ""
        err, title = AS.AXUIElementCopyAttributeValue(win, "AXTitle", None)
        return str(title) if err == 0 and title else ""
    except Exception:
        return ""


def _refresh_workspace() -> None:
    """NSWorkspace only learns about launched/quit apps while a run loop turns. The notch engine runs
    one on its main thread; anything else calling from the main thread (the CLI) turns it briefly."""
    import threading

    if threading.current_thread() is threading.main_thread():
        from Foundation import NSDate, NSRunLoop

        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.01))


def running_apps() -> list:
    from AppKit import NSWorkspace

    _refresh_workspace()

    # activationPolicy 0 = regular apps with a Dock icon
    return [a for a in NSWorkspace.sharedWorkspace().runningApplications() if a.activationPolicy() == 0]


def find_running(name: str):
    n = name.lower()
    for a in running_apps():
        if str(a.localizedName() or "").lower() == n:
            return a
    return None
