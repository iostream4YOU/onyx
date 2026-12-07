"""Music playback control for Spotify or Apple Music."""

from __future__ import annotations

import re
import time
import unicodedata
from collections import Counter, deque
from functools import lru_cache
from difflib import SequenceMatcher
from typing import Literal

from onyx.mac.osa import MacError, applescript, find_running, q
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

def _song_parts(query: str) -> tuple[str, str]:
    request = query.strip()
    version = re.fullmatch(r"(.+?)\s+(?:version|remix)\s+of\s+(.+)", request, re.I)
    if version:
        mix_artist = re.sub(r"['’]s$", "", version[1], flags=re.I)
        title, artist = _song_parts(version[2])
        return f"{title} (Remix)", f"{artist} & {mix_artist}" if artist else mix_artist
    title, *artists = re.split(r"\s+by\s+", request, maxsplit=1, flags=re.I)
    return title, artists[0] if artists else ""


def _artist_key(name: str) -> str:
    name = unicodedata.normalize("NFKD", name.strip().casefold()).removeprefix("the ")
    key = "".join(ch for ch in name if ch.isalnum())
    return {"jz": "jayz", "kanye": "kanyewest", "ye": "kanyewest"}.get(key, key)


def _title_key(title: str) -> str:
    title = "".join(ch for ch in unicodedata.normalize("NFKD", title.casefold())
                    if not unicodedata.combining(ch))
    title = re.sub(r"^(?:o|oh|zero) three\b", "03", title)
    # A featured artist isn't part of the title: "Starboy (feat. Daft Punk)" is the song "Starboy".
    title = re.sub(r"\s*[(\[](?:feat\.?|ft\.?|featuring|with)\s[^)\]]*[)\]]", "", title)
    return " ".join(re.findall(r"\w+", title.replace("&", " and ")))


def _artist_names(credit: str) -> set[str]:
    names = {credit.strip()}
    names.update(part.strip() for part in re.split(r"\s+(?:&|and|with|feat\.?|featuring|ft\.?)\s+|,\s+", credit, flags=re.I))
    return {name for name in names if name}


def _artist_matches(requested: str, credit: str) -> bool:
    candidates = _artist_names(credit)
    keys = {_artist_key(candidate) for candidate in candidates}
    names = _artist_names(requested) - {requested.strip()}
    return {_artist_key(name) for name in (names or {requested})} <= keys


def _remix_base(title: str) -> str:
    """Return the base title of a release marked as a remix."""
    match = re.fullmatch(r"(.+?)\s+(?:\([^)]*\bremix\b[^)]*\)|-\s*[^-]*\bremix\b.*)", title.strip(), re.I)
    return _title_key(match[1]) if match else ""


def _closest_artist(artist: str, candidates: set[str]) -> str | None:
    """Accept a close spelling only when it identifies one catalog artist."""
    key = _artist_key(artist)
    if not key:
        return None
    ranked = sorted(
        ((SequenceMatcher(None, key, _artist_key(name), autojunk=False).ratio(), name) for name in candidates),
        reverse=True,
    )
    if not ranked:
        return None
    consonants = re.sub("[aeiou]", "", key)
    if len(consonants) >= 4:
        # ASR can insert or drop vowel sounds while keeping the consonants intact.
        ranked = sorted(
            ((max(score, 0.93) if score >= 0.70 and re.sub("[aeiou]", "", _artist_key(name)) == consonants
              else score, name) for score, name in ranked),
            reverse=True,
        )
    score, name = ranked[0]
    runner_up = ranked[1][0] if len(ranked) > 1 else 0.0
    if score == 1.0 or (len(key) >= 5 and score >= 0.8):
        if score - runner_up >= 0.08:
            return name
    return None


def _store_country() -> str:
    try:
        from Foundation import NSLocale

        return str(NSLocale.currentLocale().countryCode() or "US").lower()
    except Exception:
        return "us"


def _library_play(query: str) -> str:
    """Play the best match from the user's own Music library, if it's there."""
    title, artist = _song_parts(query)
    out = applescript(f'''tell application "Music"
        set r to (search library playlist 1 for {q(title)} only songs)
        repeat with candidate in r
            set songName to name of candidate
            set songArtist to artist of candidate
            if {q(artist)} is "" or (songName is {q(title)} and songArtist is {q(artist)}) then
                play candidate
                repeat 7 times
                    if player state is playing and (exists current track) then
                        if name of current track is songName and artist of current track is songArtist then
                            return songName & " by " & songArtist
                        end if
                    end if
                    delay 0.15
                end repeat
                return ""
            end if
        end repeat
        return ""
    end tell''', timeout=12)
    return out.strip()


def _resume_current_track(query: str) -> str:
    """Skip the catalog when Music already has the exact requested track loaded."""
    if find_running("Music") is None:
        return ""
    title, artist = _song_parts(query)
    return applescript(f'''tell application "Music"
        if not (exists current track) then return ""
        set songName to name of current track
        set songArtist to artist of current track
        if songName is not {q(title)} then return ""
        if {q(artist)} is not "" and songArtist is not {q(artist)} then return ""
        if player state is not playing then play
        repeat 6 times
            if player state is playing then return songName & " by " & songArtist
            delay 0.15
        end repeat
        return ""
    end tell''', timeout=3)


@lru_cache(maxsize=128)
def _search_catalog(country: str, term: str, filters: tuple, interval: int) -> tuple[dict, ...]:
    """Cache Apple's public catalog results in memory in five-minute intervals."""
    return _catalog_rows("search", country=country, term=term, **dict(filters))


def _catalog_rows(endpoint: str, **params) -> tuple[dict, ...]:
    import json
    import urllib.parse
    import urllib.request

    query = urllib.parse.urlencode(params)
    with urllib.request.urlopen(f"https://itunes.apple.com/{endpoint}?{query}", timeout=8) as response:
        return tuple(row for row in json.load(response).get("results", []) if row.get("kind", "song") == "song")


def catalog_lookup(query: str, country: str = "") -> dict | None:
    """Find a song in the Apple Music catalog (Apple's public search, no account needed).

    Apple's song search sometimes leaves a hit out (it may list only covers, remixes or the video), so the
    broader music search is tried too. Among songs with exactly the asked-for title, the artist with the
    most versions of it wins: that is almost always the original, not a cover."""
    country = country or _store_country()
    title, artist = _song_parts(query)
    requested_remix = _remix_base(title)
    searches = [
        (f"{title} {artist.replace('&', ' ')}" if requested_remix else query, {"entity": "song", "limit": 10}),
    ]
    if artist:
        # The search index can bury a valid title well below the initial results.
        # Removing the spoken delimiter gives Apple the actual title and credit keywords.
        artists = re.sub(r"\s+(?:and|&|with)\s+", " ", artist, flags=re.I)
        searches.append((f"{title} {artists}", {"entity": "song", "limit": 100}))
    searches.append((title if artist else query, {"media": "music", "limit": 40 if artist else 25}))
    matches: dict[str, dict] = {}
    remixes: dict[str, dict] = {}
    fallback: list[tuple[float, dict]] = []
    wanted = _title_key(title)
    for term, extra in searches:
        songs = _search_catalog(country, term.casefold(), tuple(extra.items()), int(time.monotonic() // 300))
        exact = [song for song in songs if _title_key(str(song.get("trackName", ""))) == wanted
                 or (requested_remix and _remix_base(str(song.get("trackName", ""))) == requested_remix)]
        if artist:
            for song in exact:
                candidate = str(song.get("artistName", "")).strip().casefold()
                if _artist_matches(artist, candidate):
                    return song
                if candidate:
                    matches.setdefault(candidate, song)
        elif exact:
            top = Counter(x.get("artistName", "") for x in exact).most_common(1)[0][0]
            return next(x for x in exact if x.get("artistName", "") == top)
        for song in songs:
            candidate_name = str(song.get("trackName", ""))
            candidate_title = _title_key(candidate_name)
            if artist and _remix_base(candidate_name) == wanted:
                remixes.setdefault(song.get("artistName", "").casefold(), song)
            if artist and not _artist_matches(artist, str(song.get("artistName", ""))):
                continue
            if requested_remix:
                continue  # An explicit version must retain both its base title and remix marker.
            score = SequenceMatcher(None, wanted, candidate_title, autojunk=False).ratio()
            if artist and _remix_base(candidate_name) == wanted:
                score = 0.92
            if artist and re.sub(r"^\d{2} ", "", candidate_title) == wanted:
                score = 0.93
            if score >= (0.8 if artist else 0.9):
                fallback.append((score, song))
    if fallback:
        best, track = max(fallback, key=lambda entry: entry[0])
        if all(best - score >= 0.08 or _title_key(song["trackName"]) == _title_key(track["trackName"])
               for score, song in fallback):
            return track
    if artist:
        requested = _artist_names(artist) - {artist.strip()} or {artist}
        for candidates in (matches, remixes):
            credited = {name.casefold() for credit in candidates for name in _artist_names(credit)}
            resolved = [_closest_artist(part, credited) for part in requested]
            if all(resolved):
                matching = [song for credit, song in candidates.items()
                            if all(_artist_matches(part, credit) for part in resolved)]
                if len(matching) == 1:
                    return matching[0]
    return None


def _press_selected_play(timeout: float = 7.0, title: str = "", track_number: int = 0) -> bool:
    """On a Music album page opened for one song, that song's row has its own Play button: find the
    row (by the song's title, or the selected row) through the Accessibility tree and press it.

    Newer Music versions highlight the row without reporting it as selected, so the title is tried
    first. Each element costs one batched Accessibility call, and lists are walked through their
    visible rows first (Music scrolls the song into view): the AutoPlay queue alone holds hundreds."""
    import time as _t

    from onyx.tools.ui import _AS, _app_pid, _attr, is_trusted

    if not is_trusted():
        return False
    AS = _AS()
    pid, _ = _app_pid("Music")
    root = AS.AXUIElementCreateApplication(pid)
    want = title.strip().lower()
    names = ["AXRole", "AXChildren", "AXVisibleChildren", "AXValue", "AXDescription", "AXSelected", "AXIdentifier"]
    AS.AXUIElementSetMessagingTimeout(root, 0.3)

    def info(el):
        err, v = AS.AXUIElementCopyMultipleAttributeValues(el, names, 0, None)
        if err != 0 or not v:
            return None, [], [], None, None, False, ""
        role, kids, vis, val, desc, sel, identifier = v
        seq = lambda x: list(x) if x is not None and not isinstance(x, (str, bytes)) and hasattr(x, "__iter__") else []
        return (role if isinstance(role, str) else None, seq(kids), seq(vis),
                val if isinstance(val, str) else None, desc if isinstance(desc, str) else None, sel is True,
                identifier if isinstance(identifier, str) else "")

    def track_table(win):
        # The album table is close to the window root. Avoid descending into the Up Next queue.
        pending = deque([(win, 0)])
        while pending:
            elem, depth = pending.popleft()
            role, kids, vis, _, _, _, identifier = info(elem)
            if identifier == "trackTable":
                return elem
            if depth < 5 and role not in ("AXTable", "AXOutline", "AXRow"):
                pending.extend((child, depth + 1) for child in (vis or kids))
        return None

    def search(win, visible_only: bool, limit: int) -> bool | None:
        stack, seen = [win], 0
        while stack and seen < limit and _t.monotonic() < end:
            el = stack.pop()
            seen += 1
            role, kids, vis, _, _, sel, _ = info(el)
            if role == "AXRow":
                play, label, number = None, None, None
                inner = [(c, 0) for c in kids]
                while inner:
                    c, d = inner.pop()
                    r, ck, _, val, desc, _, _ = info(c)
                    if r == "AXButton" and (desc or "").lower() == "play":
                        play = c
                    elif want and r == "AXStaticText" and (val or "").replace("\ufffc", "").strip().lower() == want:
                        label = c
                    elif r == "AXStaticText" and val and val.isdecimal():
                        number = int(val)
                    if d < 3:
                        inner.extend((k, d + 1) for k in ck)
                correct_number = not track_number or number in (None, track_number)
                if play is not None and correct_number and (label is not None if want else sel):
                    # Music often starts playing before it answers the press, and then reports
                    # "cannot complete" (-25204) once the wait runs out: count that as pressed.
                    AS.AXUIElementSetMessagingTimeout(play, 0.35)
                    return AS.AXUIElementPerformAction(play, "AXPress") in (0, -25204)
                continue
            stack.extend(reversed(vis if visible_only and vis else kids))
        return None

    end = _t.monotonic() + timeout
    while _t.monotonic() < end:
        win = _attr(root, "AXFocusedWindow") or ((_attr(root, "AXWindows") or [None])[0])
        if win is not None:
            table = track_table(win)
            for visible_only in (True, False):
                hit = search(table if table is not None else win, visible_only, 300 if table is not None else 160)
                if hit is not None:
                    return hit
        _t.sleep(0.15)
    return False


def _wait_for_track(name: str, artist: str) -> bool:
    try:
        return applescript(f'''tell application "Music"
            repeat 20 times
                if player state is playing and (exists current track) then
                    if name of current track is {q(name)} then
                        if {q(artist)} is "" or artist of current track is {q(artist)} then return true
                    end if
                end if
                delay 0.15
            end repeat
            return false
        end tell''', timeout=5) == "true"
    except MacError:
        return False


@tool(Risk.CHANGE, hidden=True)
def play_song(query: str) -> str:
    """Play a song in Apple Music by name, e.g. "Blinding Lights", "Kesariya by Arijit Singh". Opens Music if needed.

    Args:
        query: The song, optionally with the artist.
    """
    title, artist = _song_parts(query)
    if artist and title.casefold() in {"a song", "a track", "something", "anything", "music"}:
        return _play_by_artist(artist)
    try:
        current = _resume_current_track(query)
        if current:
            return f"Playing {current} in Apple Music."
    except MacError:
        pass
    try:
        got = _library_play(query)
        if got:
            return f"Playing {got} in Apple Music."
    except MacError:
        pass
    hit = catalog_lookup(query)
    if not hit:
        raise MacError(f"I couldn't find {query} on Apple Music.")
    return _play_catalog_track(hit)


def _open_catalog_track(hit: dict) -> bool:
    import subprocess

    name, artist = hit["trackName"], hit.get("artistName", "")
    track_number = hit.get("trackNumber", 0)
    url = str(hit.get("trackViewUrl", "")).split("&uo=")[0].replace("https://", "music://")
    before = _front_app()
    subprocess.run(["open", url], check=True, capture_output=True, timeout=15)
    try:
        for timeout in (7.0, 2.0):
            # Music sometimes exposes the row just before it can accept a Play action.
            if _press_selected_play(timeout=timeout, title=name, track_number=track_number) and _wait_for_track(name, artist):
                return True
        return False
    finally:
        _step_back(before)


def _front_app():
    try:
        from AppKit import NSWorkspace

        return NSWorkspace.sharedWorkspace().frontmostApplication()
    except Exception:
        return None


def _step_back(previous) -> None:
    """Playing a catalog song has to open its page in Music. Once it plays (or gives up), put the
    user back where they were instead of leaving the Music window in front of their work."""
    try:
        name = str(previous.localizedName() or "") if previous is not None else ""
        if not name or name == "Music":
            return
        applescript('tell application "System Events" to set visible of process "Music" to false', timeout=3)
        previous.activateWithOptions_(0)
    except Exception:
        pass


def _play_catalog_track(hit: dict) -> str:
    name, artist = hit["trackName"], hit.get("artistName", "")
    if _open_catalog_track(hit):
        return f"Playing {name} by {artist} in Apple Music."
    if hit.get("artistId") and artist:
        try:
            alternatives = _catalog_rows("lookup", id=hit["artistId"], entity="song", limit=200,
                                         country=_store_country())
        except OSError:
            alternatives = ()
        for alt in alternatives:
            credit = alt.get("artistName", "")
            if (alt.get("trackId") != hit.get("trackId") and alt.get("trackViewUrl")
                    and _title_key(alt.get("trackName", "")) == _title_key(name)
                    and _artist_matches(artist, credit) and _artist_matches(credit, artist)):
                if _open_catalog_track(alt):
                    return f"Playing {name} by {artist} in Apple Music."
                break
    return f"I opened {name} by {artist} in Apple Music; press play to start it."


@tool(Risk.CHANGE, hidden=True)
def play_another_by_artist() -> str:
    """Play a different song by the artist of the current Apple Music track."""
    if find_running("Music") is None:
        raise MacError("Play a song in Apple Music first so I know which artist you mean.")
    current = applescript('''tell application "Music"
        if not (exists current track) then return ""
        return (name of current track) & linefeed & (artist of current track)
    end tell''', timeout=3)
    title, _, artist = current.partition("\n")
    if not artist:
        raise MacError("I couldn't identify the artist of the current Apple Music track.")
    return _play_by_artist(artist, excluding=title)


def _play_by_artist(artist: str, excluding: str = "") -> str:
    filters = (("entity", "song"), ("attribute", "artistTerm"), ("limit", 30))
    songs = _search_catalog(_store_country(), artist.casefold(), filters, int(time.monotonic() // 300))
    eligible = [song for song in songs if song.get("trackViewUrl") and song.get("trackName")
                and _title_key(song["trackName"]) != _title_key(excluding)]
    for song in eligible:
        if _artist_matches(artist, song.get("artistName", "")):
            return _play_catalog_track(song)
    credited = {name.casefold() for song in eligible for name in _artist_names(song.get("artistName", ""))}
    closest = _closest_artist(artist, credited)
    if closest:
        return _play_catalog_track(next(song for song in eligible if _artist_matches(closest, song["artistName"])))
    raise MacError(f"I couldn't find a matching song by {artist} on Apple Music.")


# ---------------------------------------------------------------- Apple Music connector

def _music(script: str, timeout: float = 5) -> str:
    if find_running("Music") is None:
        raise MacError("Apple Music isn't playing anything yet. Ask me to play a song first.")
    return applescript(f'tell application "Music"\n{script}\nend tell', timeout=timeout)


@tool(Risk.CHANGE, hidden=True)
def play_playlist(name: str) -> str:
    """Play one of the user's Apple Music playlists by name, e.g. "Favourite Songs", "Gym".

    Args:
        name: The playlist name or part of it.
    """
    out = applescript(f"""tell application "Music"
        set hits to (every playlist whose name is {q(name)})
        if hits is {{}} then set hits to (every playlist whose name contains {q(name)})
        if hits is {{}} then return ""
        set p to item 1 of hits
        play p
        return name of p
    end tell""", timeout=10)
    if not out:
        raise MacError(f"You don't have a playlist called {name} in Apple Music.")
    return f"Playing your {out} playlist."


@tool(Risk.CHANGE, hidden=True)
def music_shuffle(on: bool = True) -> str:
    """Turn shuffle on or off in Apple Music.

    Args:
        on: True to shuffle, False to play in order.
    """
    _music(f"set shuffle enabled to {'true' if on else 'false'}")
    return "Shuffle is on." if on else "Shuffle is off."


@tool(Risk.CHANGE, hidden=True)
def music_repeat(mode: Literal["off", "one", "all"] = "all") -> str:
    """Set repeat in Apple Music: off, one (this song) or all.

    Args:
        mode: off, one or all.
    """
    _music(f"set song repeat to {mode}")
    return {"off": "Repeat is off.", "one": "Repeating this song.", "all": "Repeating all."}[mode]


@tool(Risk.CHANGE, hidden=True)
def music_seek(seconds: int) -> str:
    """Skip forward (positive) or back (negative) in the current Apple Music song.

    Args:
        seconds: How far to move, e.g. 30 or -15.
    """
    _music(f"set player position to ((player position) + ({int(seconds)}))")
    return f"Skipped {'ahead' if seconds >= 0 else 'back'} {abs(int(seconds))} seconds."


@tool(Risk.CHANGE, hidden=True)
def favorite_song() -> str:
    """Add the current Apple Music song to Favourites (the star / love)."""
    title = _music("""if not (exists current track) then return ""
    try
        set favorited of current track to true
    on error
        set loved of current track to true
    end try
    return name of current track""")
    if not title:
        raise MacError("Nothing is playing in Apple Music.")
    return f"Added {title} to your favourites."
