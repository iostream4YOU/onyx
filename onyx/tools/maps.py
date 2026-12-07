"""Maps: directions, places nearby and showing a place, in Apple Maps (or Google Maps in the browser).

Settings key "maps_app" picks "Apple Maps" (default) or "Google Maps".
"""

from __future__ import annotations

import subprocess
import urllib.parse
from typing import Literal

from onyx.tools.registry import Risk, tool

_APPLE_FLAG = {"driving": "d", "walking": "w", "transit": "r", "cycling": "c"}


def _app() -> str:
    from onyx import settings

    return "Google Maps" if str(settings.get("maps_app", "Apple Maps")).lower().startswith("google") else "Apple Maps"


def _open(url: str) -> None:
    from onyx import settings

    if url.startswith("maps://"):
        cmd = ["open", url]
    else:
        cmd = ["open", "-a", settings.get("browser", "Brave Browser"), url]
    subprocess.run(cmd, check=True, capture_output=True, timeout=15)


def directions_url(destination: str, origin: str = "", mode: str = "driving", app: str = "Apple Maps") -> str:
    mode = mode if mode in _APPLE_FLAG else "driving"
    if app == "Google Maps":
        params = {"api": "1", "destination": destination, "travelmode": "bicycling" if mode == "cycling" else mode}
        if origin:
            params["origin"] = origin
        return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode(params)
    params = {"daddr": destination, "dirflg": _APPLE_FLAG[mode]}
    if origin:
        params["saddr"] = origin
    return "maps://?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)


def search_url(query: str, app: str = "Apple Maps") -> str:
    if app == "Google Maps":
        return "https://www.google.com/maps/search/?" + urllib.parse.urlencode({"api": "1", "query": query})
    return "maps://?" + urllib.parse.urlencode({"q": query}, quote_via=urllib.parse.quote)


@tool(Risk.CHANGE, hidden=True)
def get_directions(destination: str, origin: str = "",
                   mode: Literal["driving", "walking", "transit", "cycling"] = "driving") -> str:
    """Show directions to a place in Maps.

    Args:
        destination: Where to go, e.g. "Pune airport" or an address.
        origin: Where to start; leave empty for the current location.
        mode: driving, walking, transit or cycling.
    """
    app = _app()
    _open(directions_url(destination, origin, mode, app))
    how = {"driving": "Driving", "walking": "Walking", "transit": "Transit", "cycling": "Cycling"}.get(mode, "Driving")
    return f"{how} directions to {destination} are open in {app}."


@tool(Risk.CHANGE, hidden=True)
def search_nearby(query: str) -> str:
    """Find places near the user in Maps, e.g. "coffee", "petrol pump", "pharmacy".

    Args:
        query: What to look for.
    """
    app = _app()
    q = query if app == "Apple Maps" or "near" in query.lower() else f"{query} near me"
    _open(search_url(q, app))
    return f"Showing {query} near you in {app}."


@tool(Risk.CHANGE, hidden=True)
def show_on_map(place: str) -> str:
    """Show a place or address on the map.

    Args:
        place: The place, e.g. "Eiffel Tower" or "Koregaon Park, Pune".
    """
    app = _app()
    _open(search_url(place, app))
    return f"{place} is on the map in {app}."
