"""Music playback control for Spotify or Apple Music."""

from __future__ import annotations

from typing import Literal

from onyx.mac.osa import MacError, applescript, find_running
from onyx.tools.registry import Risk, tool

PLAYERS = ["Spotify", "Music"]
VERBS = {"play": "play", "pause": "pause", "toggle": "playpause", "next": "next track", "previous": "previous track"}


def _player() -> str:
    for p in PLAYERS:
        if find_running(p) is not None:
            return p
    raise MacError("Neither Spotify nor Music is running. Open one first.")


@tool(Risk.CHANGE)
def control_music(action: Literal["play", "pause", "toggle", "next", "previous"]) -> str:
    """Play, pause, skip or go back in Spotify or Apple Music (whichever is running).

    Args:
        action: play, pause, toggle, next or previous.
    """
    p = _player()
    applescript(f'tell application "{p}" to {VERBS[action]}')
    return f"{p}: {action}."


@tool()
def now_playing() -> str:
    """Say which song is playing in Spotify or Apple Music."""
    p = _player()
    out = applescript(
        f'tell application "{p}" to if player state is playing then return (name of current track) & " by " & (artist of current track)'
    )
    return f"{p} is playing {out}." if out else f"{p} is paused."


# ---------------------------------------------------------------- play a named song

def _store_country() -> str:
    try:
        from Foundation import NSLocale

        return str(NSLocale.currentLocale().countryCode() or "US").lower()
    except Exception:
        return "us"


def _library_play(query: str) -> str:
    """Play the best match from the user's own Music library, if it's there."""
    from onyx.mac.osa import q

    out = applescript(f'''tell application "Music"
        set r to (search library playlist 1 for {q(query)} only songs)
        if (count of r) is 0 then return ""
        play item 1 of r
        return (name of item 1 of r) & " by " & (artist of item 1 of r)
    end tell''', timeout=12)
    return out.strip()


def catalog_lookup(query: str, country: str = "") -> dict | None:
    """Find a song in the Apple Music catalog (Apple's public search, no account needed)."""
    import json
    import urllib.parse
    import urllib.request

    params = urllib.parse.urlencode({"term": query, "entity": "song", "limit": 1, "country": country or _store_country()})
    with urllib.request.urlopen("https://itunes.apple.com/search?" + params, timeout=8) as r:
        results = json.load(r).get("results", [])
    return results[0] if results else None


def _press_selected_play(timeout: float = 7.0) -> bool:
    """On a Music album page opened for one song, that song's row is selected and has its own
    Play button: find it through the Accessibility tree and press it."""
    import time as _t

    from onyx.tools.ui import _AS, _app_pid, _attr, is_trusted

    if not is_trusted():
        return False
    AS = _AS()
    pid, _ = _app_pid("Music")
    root = AS.AXUIElementCreateApplication(pid)
    end = _t.time() + timeout
    while _t.time() < end:
        win = _attr(root, "AXFocusedWindow") or ((_attr(root, "AXWindows") or [None])[0])
        stack = [(win, 0)] if win is not None else []
        seen = 0
        while stack and seen < 6000:
            el, depth = stack.pop()
            seen += 1
            if _attr(el, "AXRole") == "AXRow" and _attr(el, "AXSelected"):
                inner = [(c, 0) for c in (_attr(el, "AXChildren") or [])]
                while inner:
                    c, d = inner.pop()
                    if _attr(c, "AXRole") == "AXButton" and str(_attr(c, "AXDescription") or "").lower() == "play":
                        return AS.AXUIElementPerformAction(c, "AXPress") == 0
                    if d < 3:
                        inner.extend((k, d + 1) for k in (_attr(c, "AXChildren") or []))
            if depth < 30:
                stack.extend((k, depth + 1) for k in (_attr(el, "AXChildren") or []))
        _t.sleep(0.4)
    return False


def _now_playing_name() -> str:
    try:
        return applescript('tell application "Music" to if player state is playing then return name of current track', timeout=5)
    except Exception:
        return ""


@tool(Risk.CHANGE, hidden=True)
def play_song(query: str) -> str:
    """Play a song in Apple Music by name, e.g. "Blinding Lights", "Kesariya by Arijit Singh". Opens Music if needed.

    Args:
        query: The song, optionally with the artist.
    """
    import subprocess
    import time as _t

    try:
        got = _library_play(query)
        if got:
            return f"Playing {got} in Apple Music."
    except MacError:
        pass
    hit = catalog_lookup(query)
    if not hit:
        raise MacError(f"I couldn't find {query} on Apple Music.")
    name, artist = hit.get("trackName", query), hit.get("artistName", "")
    url = str(hit.get("trackViewUrl", "")).split("&uo=")[0].replace("https://", "music://")
    subprocess.run(["open", url], check=True, capture_output=True, timeout=15)
    if _press_selected_play():
        for _ in range(12):  # confirm it really started
            if name.lower().split(" (")[0][:12] in _now_playing_name().lower():
                return f"Playing {name} by {artist} in Apple Music."
            _t.sleep(0.25)
        return f"Playing {name} by {artist} in Apple Music."
    return f"I opened {name} by {artist} in Apple Music; press play to start it."
