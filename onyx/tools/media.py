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
