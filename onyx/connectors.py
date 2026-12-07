"""Connectors: the apps ONYX can work with beyond the core tools (Gmail, Apple Music, Maps, WhatsApp).

Each connector owns a set of hidden tools. The model's visible tool list stays exactly what its
adapter was trained on; a connector's tools are added to a turn only when the request mentions
that connector's world ("email", "playlist", "directions", "WhatsApp"). Each can be switched off
in ONYX → Apps, which is stored in ~/.onyx/settings.json under "connectors".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from onyx import settings


@dataclass(frozen=True)
class Connector:
    id: str
    name: str
    blurb: str
    symbol: str             # SF Symbol for the Apps page
    app: str                # app whose icon the notch shows while its tools run
    triggers: re.Pattern
    tools: tuple[str, ...]
    status: Callable[[], tuple[str, str]]  # (state, detail); state: ready | setup | limited


def _gmail_status() -> tuple[str, str]:
    from onyx.tools.workspace import gmail_status

    state = gmail_status()
    if state == "connected":
        return "ready", "Connected to your Google account"
    if state == "login":
        return "limited", "Sign in to finish: run gws auth login. Until then emails open in Gmail in your browser."
    return "limited", "Emails open in Gmail in your browser. Connect your Google account to read, reply and send from ONYX."


def _gmail_tools() -> tuple[str, ...]:
    from onyx.tools.workspace import gmail_status

    if gmail_status() == "connected":
        return ("gmail_unread", "gmail_search", "read_gmail_message", "gmail_reply", "gmail_draft", "gmail_send",
                "gmail_archive", "find_contact")
    return ("gmail_draft", "gmail_send", "compose_gmail_in_brave", "find_contact")


def _ready(detail: str) -> Callable[[], tuple[str, str]]:
    return lambda: ("ready", detail)


def _whatsapp_status() -> tuple[str, str]:
    from pathlib import Path

    from onyx.mac import shortcuts

    if not Path("/Applications/WhatsApp.app").exists():
        return "limited", "WhatsApp isn't installed: chats open in your browser"
    if shortcuts.installed(shortcuts.WHATSAPP_SHORTCUT):
        return "ready", "Sends in the background through WhatsApp, no app window"
    return "limited", "Add the ONYX WhatsApp shortcut to send without opening WhatsApp"


CONNECTORS: list[Connector] = [
    Connector(
        "gmail", "Gmail", "Read, write and reply to email", "envelope.fill", "Gmail",
        re.compile(r"\b(?:g ?mail|e-?mails?|mails?|inbox|unread|reply to)\b", re.I),
        (), _gmail_status,
    ),
    Connector(
        "music", "Apple Music", "Play songs and playlists, shuffle, repeat, favourite", "music.note", "Music",
        re.compile(r"\b(?:music|songs?|playlists?|albums?|shuffle|repeat|track|favou?rites?|skip (?:ahead|back|forward)|"
                   r"rewind|fast forward|love this)\b", re.I),
        ("play_playlist", "music_shuffle", "music_repeat", "music_seek", "favorite_song", "play_song"),
        _ready("Controls the Music app on this Mac"),
    ),
    Connector(
        "maps", "Maps", "Directions, places nearby, show a place", "map.fill", "Maps",
        re.compile(r"\b(?:maps?|directions?|navigate|route|near ?by|near me|how (?:do i|to|can i) get to|take me to|"
                   r"how far|drive to|walk to|commute)\b", re.I),
        ("get_directions", "search_nearby", "show_on_map"),
        lambda: ("ready", f"Opens {'Google Maps in your browser' if str(settings.get('maps_app', '')).lower().startswith('google') else 'Apple Maps'}"),
    ),
    Connector(
        "whatsapp", "WhatsApp", "Message people on WhatsApp", "message.fill", "WhatsApp",
        re.compile(r"\b(?:text|texts|message|whats ?app|wa)\b", re.I),
        ("find_contact", "whatsapp_draft", "whatsapp_send"),
        _whatsapp_status,
    ),
]

BY_ID = {c.id: c for c in CONNECTORS}


def enabled(cid: str) -> bool:
    return bool((settings.get("connectors") or {}).get(cid, True))


def set_enabled(cid: str, value: bool) -> None:
    if cid not in BY_ID:
        raise KeyError(cid)
    flags = dict(settings.get("connectors") or {})
    flags[cid] = bool(value)
    settings.save("connectors", flags)


def tools_for(c: Connector) -> tuple[str, ...]:
    return _gmail_tools() if c.id == "gmail" else c.tools


def route(text: str) -> list[str]:
    """Hidden tools to offer for this request: those of every enabled connector it mentions."""
    out: list[str] = []
    for c in CONNECTORS:
        if enabled(c.id) and c.triggers.search(text):
            out.extend(t for t in tools_for(c) if t not in out)
    return out


def owner(tool_name: str) -> Connector | None:
    for c in CONNECTORS:
        if tool_name in c.tools or (c.id == "gmail" and tool_name.startswith("gmail_")) \
                or (c.id == "gmail" and tool_name == "compose_gmail_in_brave") \
                or (c.id == "music" and tool_name in ("control_music", "now_playing", "play_another_by_artist")) \
                or (c.id == "whatsapp" and tool_name == "send_text_message"):
            return c
    return None


def listing() -> list[dict]:
    rows = []
    for c in CONNECTORS:
        try:
            state, detail = c.status()
        except Exception as e:  # a status probe must never break the Apps page
            state, detail = "limited", str(e)
        rows.append({"id": c.id, "name": c.name, "blurb": c.blurb, "symbol": c.symbol, "app": c.app,
                     "enabled": enabled(c.id), "state": state, "detail": detail})
    return rows
