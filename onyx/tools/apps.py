"""Opening, quitting and listing apps. Names are fuzzy-matched against installed
apps, because speech recognition often gets them slightly wrong."""

from __future__ import annotations

import difflib
import functools
import re
import subprocess
from pathlib import Path

from onyx.mac.osa import MacError, find_running, running_apps
from onyx.safety.journal import undo_handler
from onyx.tools.registry import Risk, ToolOutput, tool

APP_DIRS = [
    "/Applications",
    "/Applications/Utilities",
    "/System/Applications",
    "/System/Applications/Utilities",
    "/System/Library/CoreServices/Applications",
    str(Path.home() / "Applications"),
]

ALIASES = {
    "chrome": "google chrome",
    "google": "google chrome",
    "brave": "brave browser",
    "edge": "microsoft edge",
    "firefox": "firefox",
    "notes app": "notes",
    "text edit": "textedit",
    "vscode": "visual studio code",
    "vs code": "visual studio code",
    "code": "visual studio code",
    "settings": "system settings",
    "preferences": "system settings",
    "system preferences": "system settings",
    "word": "microsoft word",
    "excel": "microsoft excel",
    "powerpoint": "microsoft powerpoint",
    "outlook": "microsoft outlook",
    "teams": "microsoft teams",
    "itunes": "music",
    "apple music": "music",
    "app store": "app store",
    "activity monitor": "activity monitor",
    "files": "finder",
    "browser": "safari",
    "mail app": "mail",
    "messages app": "messages",
    "imessage": "messages",
}


@functools.lru_cache(maxsize=1)
def installed_apps() -> dict[str, str]:
    found: dict[str, str] = {}
    for d in APP_DIRS:
        base = Path(d)
        if not base.is_dir():
            continue
        for p in base.iterdir():
            if p.suffix == ".app":
                found.setdefault(p.stem.lower(), str(p))
            elif p.is_dir() and not p.name.startswith("."):
                try:
                    for sub in p.iterdir():
                        if sub.suffix == ".app":
                            found.setdefault(sub.stem.lower(), str(sub))
                except OSError:
                    pass
    return found


def resolve_app(name: str) -> tuple[str, str]:
    """Return (display name, path) for the best matching installed app."""
    apps = installed_apps()
    n = name.lower().strip().removesuffix(".app").strip()
    aliased = n in ALIASES
    n = ALIASES.get(n, n)
    if n in apps:
        return Path(apps[n]).stem, apps[n]
    starts = [k for k in apps if k.startswith(n)]
    if starts:
        k = min(starts, key=len)
        return Path(apps[k]).stem, apps[k]
    # Fuzzy matching only for likely mis-hearings of the name itself ("calender"),
    # never for an alias whose real app isn't installed ("chrome" must not open Google Drive).
    if not aliased:
        close = difflib.get_close_matches(n, list(apps), n=1, cutoff=0.82)
        if close:
            return Path(apps[close[0]]).stem, apps[close[0]]
        contains = [k for k in apps if re.search(rf"\b{re.escape(n)}\b", k)]
        if contains:
            k = min(contains, key=len)
            return Path(apps[k]).stem, apps[k]
    suggestions = difflib.get_close_matches(n, list(apps), n=3, cutoff=0.4)
    hint = f" Closest: {', '.join(Path(apps[s]).stem for s in suggestions)}." if suggestions else ""
    raise MacError(f"I couldn't find an app called '{name}'.{hint}")


BROWSER_NAMES = {"chrome", "google chrome", "brave", "brave browser", "safari", "firefox", "arc", "edge",
                 "microsoft edge", "opera", "vivaldi", "orion", "zen", "zen browser", "chromium"}


def is_browser_name(name: str) -> bool:
    return name.lower().strip().removeprefix("the ").removesuffix(" browser").strip() in BROWSER_NAMES \
        or name.lower().strip() in BROWSER_NAMES


def preferred_browser() -> tuple[str, str]:
    """(name, path) of the browser to use when the one asked for isn't installed: the `browser`
    setting if it's installed (e.g. "Brave Browser"), else the Mac's default browser, else Safari."""
    import os

    from onyx import settings

    want = os.environ.get("ONYX_BROWSER") or settings.get("browser", "")
    if want:
        try:
            return resolve_app(want)
        except MacError:
            pass
    try:
        from AppKit import NSWorkspace
        from Foundation import NSURL

        url = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("https://example.com"))
        if url is not None:
            return Path(str(url.path())).stem, str(url.path())
    except Exception:
        pass
    return resolve_app("safari")


def resolve_browser(name: str) -> tuple[str, str, str]:
    """(name, path, note) for a browser; a browser that isn't installed falls back to the preferred
    one, and `note` says so ("Google Chrome isn't installed, so I used Brave Browser")."""
    try:
        app, path = resolve_app(name)
        return app, path, ""
    except MacError:
        if not is_browser_name(name):
            raise
        app, path = preferred_browser()
        asked = {"chrome": "Google Chrome", "edge": "Microsoft Edge"}.get(name.lower().strip(), name.strip().title())
        return app, path, f"{asked} isn't installed, so I used {app}."


@tool(Risk.CHANGE)
def open_app(name: str) -> ToolOutput:
    """Open an app, or bring it to the front if it's already running.

    Args:
        name: App name like "Safari", "Spotify" or "Notes". Approximate names are fine.
    """
    note = ""
    if is_browser_name(name):
        app, path, note = resolve_browser(name)  # "open Chrome" without Chrome: the preferred browser
    else:
        app, path = resolve_app(name)
    was_running = find_running(app) is not None
    subprocess.run(["open", "-a", path], check=True, capture_output=True, timeout=20)
    undo = None if was_running else {"kind": "quit_app", "app": app}
    return ToolOutput(f"{note + ' ' if note else ''}{app} is open and in front.", undo=undo, summary=f"Opened {app}")


@tool(Risk.CHANGE)
def quit_app(name: str) -> ToolOutput:
    """Quit a running app. The app may ask to save unsaved work.

    Args:
        name: App name, e.g. "Spotify".
    """
    app, path = resolve_app(name)
    running = find_running(app)
    if running is None:
        return ToolOutput(f"{app} isn't running.")
    running.terminate()
    return ToolOutput(f"Asked {app} to quit.", undo={"kind": "open_app", "path": path}, summary=f"Quit {app}")


@tool()
def list_open_apps() -> str:
    """List the apps that are currently running."""
    names = sorted({str(a.localizedName()) for a in running_apps() if a.localizedName()})
    return "Running apps: " + ", ".join(names)


@undo_handler("quit_app")
def _undo_quit(r: dict) -> str:
    a = find_running(r["app"])
    if a is not None:
        a.terminate()
    return f"Closed {r['app']} again."


@undo_handler("open_app")
def _undo_open(r: dict) -> str:
    subprocess.run(["open", "-a", r["path"]], capture_output=True, timeout=20)
    return f"Reopened {Path(r['path']).stem}."
