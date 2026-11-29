"""Web: open pages, read pages, the current browser tab, and the weather."""

from __future__ import annotations

import html
import json
import re
import subprocess
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from onyx.config import get_config
from onyx.mac.osa import MacError, applescript, find_running
from onyx.tools.registry import Risk, tool

UA = "Mozilla/5.0 (Macintosh; Apple Silicon Mac OS X) Onyx/0.1"


def _get(url: str, timeout: float = 10, limit: int = 2_000_000) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit)


SITES = {"youtube": "youtube.com", "gmail": "mail.google.com", "github": "github.com", "google": "google.com",
         "twitter": "x.com", "x": "x.com", "reddit": "reddit.com", "linkedin": "linkedin.com", "chatgpt": "chatgpt.com",
         "netflix": "netflix.com", "amazon": "amazon.com", "wikipedia": "wikipedia.org", "maps": "maps.google.com"}
# Each browser searches with its natural engine; ONYX_SEARCH_URL overrides (query is appended).
SEARCH_URLS = {"brave browser": "https://search.brave.com/search?q=", "default": "https://www.google.com/search?q="}


def _check_url(url: str) -> str:
    url = url.strip()
    if url.lower() in SITES:
        url = SITES[url.lower()]
    if not re.match(r"^https?://", url):
        if re.match(r"^[\w.-]+\.[a-z]{2,}(/.*)?$", url, re.I):
            url = "https://" + url
        else:
            raise ValueError("I can only open http or https links.")
    return url


def _browser(name: str) -> tuple[str, str] | None:
    """Resolve "brave", "chrome", "safari", ... to an installed browser app."""
    if not name.strip():
        return None
    from onyx.tools.apps import resolve_browser

    app, path, _ = resolve_browser(name)  # Chrome isn't installed? The preferred browser (e.g. Brave)
    return app, path


def _open(url: str, browser: str) -> str:
    b = _browser(browser)
    cmd = ["open", "-a", b[1], url] if b else ["open", url]
    subprocess.run(cmd, check=True, capture_output=True, timeout=20)
    return b[0] if b else "your default browser"


@tool(Risk.CHANGE)
def open_url(url: str, browser: str = "") -> str:
    """Open a web page, in a specific browser if the user names one.

    Args:
        url: The address or site, e.g. "github.com", "https://news.ycombinator.com" or "youtube".
        browser: Optional browser, e.g. "Brave", "Chrome", "Safari", "Arc", "Firefox". Empty = default browser.
    """
    url = _check_url(url)
    where = _open(url, browser)
    return f"Opened {url} in {where}."


# Searching only sends the query to a fixed search engine, so it may run on untrusted text (e.g. a selection).
@tool(Risk.CHANGE, taint_safe=True)
def search_web(query: str, browser: str = "") -> str:
    """Search the web in a browser, e.g. "search best ramen in Tokyo on Brave".

    Args:
        query: What to search for, exactly as the user said it.
        browser: Only if the user names a browser app: "Brave", "Chrome", "Safari", "Arc", "Firefox". "On Google" means the search engine, so leave this empty.
    """
    import os

    b = _browser(browser)
    base = os.environ.get("ONYX_SEARCH_URL") or SEARCH_URLS.get((b[0] if b else "").lower(), SEARCH_URLS["default"])
    where = _open(base + urllib.parse.quote_plus(query), browser)
    return f"Searching for '{query}' in {where}."


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form"}

    def __init__(self) -> None:
        super().__init__()
        self.out: list[str] = []
        self.skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        if tag == "title":
            self._in_title = True
        if tag in ("p", "br", "li", "h1", "h2", "h3", "h4", "tr", "div"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.out.append(data)


def html_to_text(raw: str) -> tuple[str, str]:
    p = _Text()
    p.feed(raw)
    text = html.unescape("".join(p.out))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return p.title.strip(), text


@tool(untrusted=True)
def read_webpage(url: str, max_chars: int = 4000) -> str:
    """Download a web page and return its readable text.

    Args:
        url: The page address.
        max_chars: How much text to return.
    """
    url = _check_url(url)
    raw = _get(url).decode("utf-8", errors="replace")
    title, text = html_to_text(raw)
    return f"Title: {title}\n{text[:max_chars]}"


BROWSERS = {
    "Safari": 'tell application "Safari" to return (name of current tab of front window) & "\n" & (URL of current tab of front window)',
    "Google Chrome": 'tell application "Google Chrome" to return (title of active tab of front window) & "\n" & (URL of active tab of front window)',
    "Arc": 'tell application "Arc" to return (title of active tab of front window) & "\n" & (URL of active tab of front window)',
    "Brave Browser": 'tell application "Brave Browser" to return (title of active tab of front window) & "\n" & (URL of active tab of front window)',
    "Microsoft Edge": 'tell application "Microsoft Edge" to return (title of active tab of front window) & "\n" & (URL of active tab of front window)',
}


@tool(untrusted=True)
def get_browser_tab() -> str:
    """See which web page the user is looking at right now: title and URL of the current browser tab."""
    errors = []
    for app, script in BROWSERS.items():
        if find_running(app) is None:
            continue
        try:
            title, _, url = applescript(script, timeout=8).partition("\n")
            return f"{app}: {title}\n{url}"
        except MacError as e:
            errors.append(f"{app}: {e}")
    if errors:
        raise MacError("; ".join(errors))
    return "No supported browser is open."


WMO = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "foggy", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
    66: "freezing rain", 67: "heavy freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "rain showers", 81: "heavy showers", 82: "violent showers", 85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorms", 96: "thunderstorms with hail", 99: "severe thunderstorms with hail",
}


@tool()
def get_weather(location: str = "") -> str:
    """Current weather and today's/tomorrow's forecast (Open-Meteo, no account needed).

    Args:
        location: City name, e.g. "Pune". Leave empty for the user's home city.
    """
    location = location.strip() or get_config().home_city
    if not location:
        raise ValueError("Which city? (Set ONYX_HOME_CITY to make this the default.)")
    geo = json.loads(_get("https://geocoding-api.open-meteo.com/v1/search?count=1&name=" + urllib.parse.quote(location)))
    if not geo.get("results"):
        raise ValueError(f"I couldn't find a place called {location}.")
    g = geo["results"][0]
    q = urllib.parse.urlencode({
        "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto", "forecast_days": 2,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
    })
    w = json.loads(_get("https://api.open-meteo.com/v1/forecast?" + q))
    c, d = w["current"], w["daily"]
    place = ", ".join(x for x in (g.get("name"), g.get("admin1"), g.get("country")) if x)
    lines = [
        f"{place}: now {c['temperature_2m']:.0f}°C (feels {c['apparent_temperature']:.0f}°C), "
        f"{WMO.get(c['weather_code'], 'unknown')}, wind {c['wind_speed_10m']:.0f} km/h, humidity {c['relative_humidity_2m']}%."
    ]
    for i, label in enumerate(("Today", "Tomorrow")):
        lines.append(
            f"{label}: {WMO.get(d['weather_code'][i], '')}, {d['temperature_2m_min'][i]:.0f} to {d['temperature_2m_max'][i]:.0f}°C, "
            f"{d['precipitation_probability_max'][i]}% chance of rain."
        )
    return "\n".join(lines)


# ---------------------------------------------------------------- fast-path helpers
# Used by onyx.agent.fastpath for instant commands. Deliberately not tools: the model's
# tool list (and its cached prompt) stays unchanged.

SITE_SEARCH = {
    "youtube": "https://www.youtube.com/results?search_query=",
    "google": "https://www.google.com/search?q=",
    "google images": "https://www.google.com/search?tbm=isch&q=",
    "images": "https://www.google.com/search?tbm=isch&q=",
    "amazon": "https://www.amazon.com/s?k=",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
    "reddit": "https://www.reddit.com/search/?q=",
    "github": "https://github.com/search?q=",
    "maps": "https://www.google.com/maps/search/",
    "google maps": "https://www.google.com/maps/search/",
    "spotify": "https://open.spotify.com/search/",
    "x": "https://x.com/search?q=",
    "twitter": "https://x.com/search?q=",
    "duckduckgo": "https://duckduckgo.com/?q=",
    "bing": "https://www.bing.com/search?q=",
    "brave search": "https://search.brave.com/search?q=",
    "perplexity": "https://www.perplexity.ai/search?q=",
    "chatgpt": "https://chatgpt.com/?q=",
}
SITE_NAMES = {"youtube": "YouTube", "google": "Google", "google images": "Google Images", "images": "Google Images",
              "amazon": "Amazon", "wikipedia": "Wikipedia", "reddit": "Reddit", "github": "GitHub", "maps": "Maps",
              "google maps": "Google Maps", "spotify": "Spotify", "x": "X", "twitter": "X", "duckduckgo": "DuckDuckGo",
              "bing": "Bing", "brave search": "Brave Search", "perplexity": "Perplexity", "chatgpt": "ChatGPT"}


def site_search_url(site: str, query: str) -> str:
    base = SITE_SEARCH[site.lower()]
    q = urllib.parse.quote(query) if base.endswith("/") else urllib.parse.quote_plus(query)
    return base + q


def front_tab() -> tuple[str, str] | None:
    """(browser app, URL) of the current tab in the frontmost supported browser, or None."""
    from onyx.mac.osa import frontmost_app

    try:
        front = frontmost_app()
    except Exception:
        front = ""
    order = sorted(BROWSERS, key=lambda a: a != front)
    for app in order:
        if find_running(app) is None:
            continue
        try:
            _, _, url = applescript(BROWSERS[app], timeout=6).partition("\n")
            return app, url.strip()
        except MacError:
            continue
    return None


def navigate_tab(app: str, url: str) -> None:
    """Load url in the current tab of a browser (instead of opening another tab)."""
    url = _check_url(url)
    if app == "Safari":
        applescript(f'tell application "Safari" to set URL of current tab of front window to {json.dumps(url)}', timeout=6)
    else:
        applescript(f'tell application {json.dumps(app)} to set URL of active tab of front window to {json.dumps(url)}', timeout=6)


def youtube_results(query: str, limit: int = 5) -> list[str]:
    """Watch URLs of the top YouTube results for a query, in page order."""
    raw = _get(site_search_url("youtube", query), timeout=6).decode("utf-8", "ignore")
    ids: list[str] = []
    for vid in re.findall(r'"videoRenderer":\{"videoId":"([\w-]{11})"', raw) or re.findall(r'"videoId":"([\w-]{11})"', raw):
        if vid not in ids:
            ids.append(vid)
        if len(ids) >= limit:
            break
    return [f"https://www.youtube.com/watch?v={v}" for v in ids]
