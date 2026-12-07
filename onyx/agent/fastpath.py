"""Instant commands: the common requests ONYX can do without the language model.

"Open Chrome and search up the Avengers trailer on YouTube", "volume 30", "next song",
"set a timer for 10 minutes", "play lo-fi on YouTube": these have one obvious meaning,
so waiting seconds for a 4B model to work it out is wasted time. A small grammar parses
the request into tool calls in well under a millisecond, and they run through the same
safety pipeline as the model's own calls (policy, confirmation, journal, undo).

The parser is deliberately conservative: it only answers when the *whole* request
parses. Anything it doesn't fully understand ("open the file I downloaded yesterday",
"search for that error") goes to the model as before.
"""

from __future__ import annotations

import datetime as dt
import re
import urllib.parse
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Callable

BROWSERS = {"brave": "Brave Browser", "brave browser": "Brave Browser", "chrome": "Google Chrome",
            "google chrome": "Google Chrome", "safari": "Safari", "firefox": "Firefox", "arc": "Arc",
            "edge": "Microsoft Edge", "microsoft edge": "Microsoft Edge", "opera": "Opera", "vivaldi": "Vivaldi",
            "orion": "Orion", "zen": "Zen Browser"}
FOLDERS = {"downloads": "Downloads", "download": "Downloads", "documents": "Documents", "desktop": "Desktop",
           "pictures": "Pictures", "photos folder": "Pictures", "music folder": "Music", "movies": "Movies",
           "home": "", "home folder": "", "applications": "/Applications"}
QUICK_NAMES = {"https://docs.new": "a new Google Doc", "https://sheets.new": "a new Google Sheet",
               "https://slides.new": "new Google Slides", "https://docs.google.com": "Google Docs",
               "https://drive.google.com": "Google Drive", "https://calendar.google.com": "Google Calendar",
               "https://web.whatsapp.com": "WhatsApp Web", "https://music.youtube.com": "YouTube Music",
               "https://mail.google.com": "Gmail"}
QUICK_SITES = {"new google doc": "https://docs.new", "new doc": "https://docs.new", "new google sheet": "https://sheets.new",
               "new sheet": "https://sheets.new", "new spreadsheet": "https://sheets.new", "new google slides": "https://slides.new",
               "google docs": "https://docs.google.com", "google drive": "https://drive.google.com",
               "google calendar": "https://calendar.google.com", "whatsapp web": "https://web.whatsapp.com",
               "youtube music": "https://music.youtube.com", "gmail": "https://mail.google.com"}


class NotHandled(Exception):
    """An instant command found it can't do this one after all (e.g. no YouTube page open):
    hand the request to the model instead."""


@dataclass
class Step:
    say: str                       # short description, e.g. "Opening Chrome"
    tool: str = ""                 # a registered tool...
    args: dict = field(default_factory=dict)
    action: Callable[[dict], str] | None = None  # ...or a small built-in action, given args
    label: str = ""                # name shown on the action's chip
    prepare: Callable[[dict], dict] | None = None  # works out the tool's args when the step runs
    use_output: bool = False       # reply with what the tool reported (e.g. the real song title), not `say`
    note: str = ""                 # e.g. "Google Chrome isn't installed": said before the step


@dataclass
class Plan:
    steps: list[Step]
    reply: str = ""                # spoken/visible answer when the steps don't produce one
    context: dict = field(default_factory=dict)  # what this plan adjusted, for follow-ups

    @property
    def summary(self) -> str:
        if self.reply:
            return self.reply
        parts = [s.say for s in self.steps if s.say]
        text = ", then ".join([parts[0]] + [p[0].lower() + p[1:] for p in parts[1:]]) if parts else "Done"
        return text + "."


# ---------------------------------------------------------------- normalising

_LEAD = re.compile(
    r"^(?:(?:hey|hi|yo|ok|okay|so|um+|uh+|er+|ugh+|hmm+|oh|alright|all right|now|and|then|also|please|kindly|just|right|"
    r"onyx|oniks|onix|on x)\b[\s,.!]*)+", re.I)
_POLITE = re.compile(
    r"^(?:(?:can|could|would|will) you(?: please)?(?: just)?|please|i want you to|i need you to|i'd like you to|"
    r"go ahead and|help me|let's|lets|i wanna|i want to)\b[\s,]*", re.I)
_TRAIL = re.compile(r"[\s,]*(?:\bplease\b|\bfor me\b|\bright now\b|\bnow\b|\bthanks?\b|\bthank you\b|\bok(?:ay)?\b)?[\s.!?]*$", re.I)


# Words speech recognition gets wrong in commands ("U2" for YouTube was heard in real use).
_HEARD = [(re.compile(r"\b(?:u2|u-2|you tube|u tube|utube|youtub|yotube|you-tube|ютуб)\b", re.I), "YouTube"),
          (re.compile(r"\b(?:(?:breve|brav)\s+browser|bray\s+bowser)\b", re.I), "Brave Browser"),
          (re.compile(r"\bg mail\b", re.I), "Gmail")]
_DEFAULT_BROWSER = re.compile(r"\s+(?:on|in|using|with)\s+(?:the\s+|my\s+|a\s+)?(?:web\s+)?(?:default\s+)?browser$", re.I)


def normalize(text: str) -> str:
    t = " ".join(text.replace("’", "'").split()).strip(" .!?,")
    for pat, rep in _HEARD:
        t = pat.sub(rep, t)
    for _ in range(4):
        before = t
        t = _LEAD.sub("", t)
        t = _POLITE.sub("", t)
        t = _TRAIL.sub("", t).strip(" .!?,")
        if t == before:
            break
    return t


# ---------------------------------------------------------------- clauses

def _browser_name(x: str) -> str | None:
    return BROWSERS.get(x.lower().strip().removeprefix("the ").strip())


def _installed(browser: str | None) -> tuple[str | None, str]:
    """The browser to really use, and a note if it had to stand in ("Google Chrome isn't installed")."""
    if not browser:
        return None, ""
    try:
        from onyx.tools.apps import resolve_browser

        app, _, note = resolve_browser(browser)
        return app, (f"{browser} isn't installed" if note else "")
    except Exception:
        return browser, ""


def _with_note(note: str, say: str) -> str:
    return f"{note}, so {say[0].lower() + say[1:]}" if note else say


def _num(x: str) -> float | None:
    words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45,
             "fifty": 50, "sixty": 60, "ninety": 90, "half an": 0.5, "half a": 0.5}
    x = x.strip().lower()
    if x in words:
        return float(words[x])
    try:
        return float(x)
    except ValueError:
        return None


def _time_clause(t: str) -> Step | None:
    # A leading acknowledgement can leak into an otherwise complete spoken clock question.
    t = re.sub(r"^(?:yeah|yep)[,.!?]\s+", "", t, flags=re.I)
    if re.fullmatch(r"(?:what(?:'s| is) the time|what time is it|time|tell me the time|what's the time now)", t, re.I):
        now = dt.datetime.now()
        return Step(say="", action=lambda a: f"It's {now:%-I:%M %p}.", label="clock")
    if re.fullmatch(r"(?:what(?:'s| is) (?:the date|today's date|the date today)|what day is (?:it|today)|"
                    r"what's today|date)", t, re.I):
        now = dt.datetime.now()
        return Step(say="", action=lambda a: f"It's {now:%A, %B} {now.day}.", label="calendar")
    return None


# ---------------------------------------------------------------- volume & brightness

# What "it" / "more" refer to: the last thing adjusted in this conversation (set by the server).
_context: ContextVar[dict] = ContextVar("fastpath_context", default={})

_UNIT = r"(?:units?|steps?|notch(?:es)?|levels?|bars?|clicks?|times?|ticks?|points?)"
_AMOUNT = r"(\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten|a couple(?: of)?|a few|couple(?: of)?)"
_SETTINGS = {
    "volume": r"(?:the\s+)?(?:volume|sound|audio)",
    "brightness": r"(?:the\s+)?(?:screen\s+brightness|display\s+brightness|brightness|screen|display)",
}
_UP = r"(?:increase|raise|turn\s+up|bump\s+up|boost|crank\s+up|pump\s+up|up|higher)"
_DOWN = r"(?:decrease|lower|reduce|turn\s+down|drop|cut|down|dim)"


def _amount(x: str | None) -> float | None:
    if not x:
        return None
    x = x.lower().strip()
    if x.startswith(("a couple", "couple")):
        return 2.0
    if x == "a few":
        return 3.0
    return _num(x)


def _level_step(setting: str, *, level: float | None = None, steps: float | None = None, percent: float | None = None) -> Step:
    """A volume/brightness change. Relative changes are worked out when the step runs (from the
    current value), so parsing a live caption never touches the Mac."""
    from onyx.tools.display import STEPS

    tool = "set_volume" if setting == "volume" else "set_brightness"

    def prepare(args: dict) -> dict:
        if level is not None:
            return {"level": int(max(0, min(100, level)))}
        if setting == "volume":
            from onyx.tools.system import _volume as current
        else:
            from onyx.tools.display import brightness as current
        delta = percent if percent is not None else (steps or 0) * 100 / STEPS
        return {"level": int(max(0, min(100, round(current() + delta))))}

    _context.get()["pending"] = {"setting": setting, "steps": steps if steps is not None else (percent / 100 * STEPS if percent else None)}
    return Step(say="", tool=tool, args={"level": level} if level is not None else {}, prepare=prepare, label=setting)


def _levels_clause(t: str) -> Step | None:
    ctx = _context.get()
    last = ctx.get("setting", "volume")
    for setting, target in list(_SETTINGS.items()) + [("it", r"(?:it|that)")]:
        name = last if setting == "it" else setting
        # absolute: "set the volume to 30", "brightness 70%", "volume at 20 percent"
        m = (re.fullmatch(rf"(?:set|turn|change|put|make|bring)\s+{target}\s+(?:to|at|up\s+to|down\s+to)\s+(\d{{1,3}})\s*(?:%|percent)?", t, re.I)
             or (setting != "it" and re.fullmatch(rf"{target}\s+(?:to\s+|at\s+)?(\d{{1,3}})\s*(?:%|percent)?", t, re.I)))
        if m:
            return _level_step(name, level=float(m.group(1)))
        # all the way: "max out the volume", "increase it to max", "full brightness", "turn the screen all the way down"
        mx = r"(?:max(?:imum)?|full|the\s+max(?:imum)?|100\s*(?:%|percent)|highest|loudest|brightest|all\s+the\s+way(?:\s+up)?)"
        mn = r"(?:min(?:imum)?|lowest|zero|0|the\s+lowest|all\s+the\s+way\s+down|quietest|dimmest|darkest)"
        if (re.fullmatch(rf"(?:(?:set|turn|put|make|crank|increase|raise|bring|pump|max)\s+)?(?:up\s+)?{target}\s+(?:up\s+)?(?:to\s+)?(?:the\s+)?{mx}(?:\s+out)?", t, re.I)
                or re.fullmatch(rf"max\s+(?:out\s+)?{target}(?:\s+out)?", t, re.I)
                or (setting != "it" and re.fullmatch(rf"(?:full|max(?:imum)?)\s+{target}", t, re.I))):
            return _level_step(name, level=100)
        if (re.fullmatch(rf"(?:(?:set|turn|put|make|bring|lower|decrease|reduce|drop)\s+)?(?:down\s+)?{target}\s+(?:down\s+)?(?:to\s+)?(?:the\s+)?{mn}", t, re.I)
                or (setting != "it" and re.fullmatch(rf"(?:min(?:imum)?|lowest)\s+{target}", t, re.I))):
            return _level_step(name, level=0)
        if re.fullmatch(rf"(?:set|turn|put|make)\s+{target}\s+(?:to\s+)?half(?:\s+way)?", t, re.I):
            return _level_step(name, level=50)
        # relative by an amount: "increase the brightness by 2 units", "turn it up 3 notches", "volume down by 10 percent"
        for direction, verb in ((1, _UP), (-1, _DOWN)):
            m = (re.fullmatch(rf"{verb}\s+{target}\s+(?:up\s+|down\s+)?(?:by\s+)?{_AMOUNT}\s*(?:more\s+)?({_UNIT}|%|percent)?(?:\s+more)?", t, re.I)
                 or re.fullmatch(rf"(?:turn|make|put|move|bring)\s+{target}\s+(?:up|down)\s+(?:by\s+)?{_AMOUNT}\s*({_UNIT}|%|percent)?(?:\s+more)?", t, re.I)
                 or (setting != "it" and re.fullmatch(rf"{target}\s+{'up' if direction > 0 else 'down'}\s+(?:by\s+)?{_AMOUNT}\s*({_UNIT}|%|percent)?", t, re.I)))
            if m:
                n = _amount(m.group(1))
                if n is None:
                    continue
                if "down" in t.lower().split() and direction > 0 and re.match(r"(?:turn|make|put|move|bring)\b", t, re.I):
                    direction = -1
                unit = (m.group(2) or "").lower()
                return _level_step(name, percent=direction * n) if unit in ("%", "percent") else _level_step(name, steps=direction * n)
        # relative, no amount: "increase the volume", "turn it down", "make the screen brighter", "a bit louder"
        for direction, verb in ((1, _UP), (-1, _DOWN)):
            if re.fullmatch(rf"(?:{verb}\s+{target}(?:\s+(?:up|down))?|(?:turn|make)\s+{target}\s+{'up' if direction > 0 else 'down'}|{target}\s+{'up' if direction > 0 else 'down'})(?:\s+a\s+(?:bit|little))?", t, re.I):
                return _level_step(name, steps=2 * direction)
    bit = r"(?:a\s+(?:bit|little|tad)\s+|slightly\s+)"
    much = r"(?:much|way|a\s+lot)\s+"
    for setting, up_words, down_words in (("volume", "louder", "quieter|softer"), ("brightness", "brighter", "dimmer|darker")):
        m = re.fullmatch(rf"(?:make\s+(?:it|the\s+\w+)\s+|turn\s+it\s+)?({bit}|{much})?({up_words}|{down_words})(?:\s+please)?", t, re.I)
        if m:
            k = 1 if m.group(1) and re.match(bit, m.group(1), re.I) else 4 if m.group(1) else 2
            return _level_step(setting, steps=k if re.fullmatch(up_words, m.group(2), re.I) else -k)
    if re.fullmatch(rf"(?:make\s+)?(?:the\s+)?screen\s+(brighter|dimmer|darker)|(?:dim|darken)\s+(?:the\s+)?(?:screen|display)", t, re.I):
        return _level_step("brightness", steps=2 if "brighter" in t.lower() else -2)
    # follow-ups: "more", "a bit more", "even more", "again", "less", "lower"
    if ctx.get("setting"):
        s = ctx.get("steps") or 2  # after an exact level ("brightness to 40") a nudge is the usual 2 steps up
        followup = t.casefold()
        if re.fullmatch(r"(?:a\s+(?:bit|little)\s+|even\s+|some\s+)?more(?:\s+than\s+that)?|(?:do\s+it\s+)?again|keep\s+going|higher|up\s+more", followup):
            return _level_step(ctx["setting"], steps=(1 if "bit" in followup or "little" in followup else abs(s)) * (1 if s > 0 else -1))
        if re.fullmatch(r"(?:a\s+(?:bit|little)\s+)?less(?:\s+than\s+that)?|(?:a\s+bit\s+)?lower|back\s+down|too\s+much", followup):
            return _level_step(ctx["setting"], steps=-(1 if ("bit" in followup or "little" in followup or "too" in followup) else max(1, abs(s) // 2)) * (1 if s > 0 else -1))
    if re.fullmatch(r"(?:mute|mute (?:it|the sound|the volume|my mac|the mac|audio)|be quiet|silence)", t, re.I):
        return Step(say="Muted", action=lambda a: _mute(True), label="mute")
    if re.fullmatch(r"unmute(?: (?:it|the sound|the volume|my mac|audio))?", t, re.I):
        return Step(say="Unmuted", action=lambda a: _mute(False), label="unmute")
    return None


def _mute(on: bool) -> str:
    from onyx.mac.osa import applescript

    applescript(f"set volume output muted {'true' if on else 'false'}")
    return "Muted." if on else "Unmuted."


def _mode_clause(t: str) -> Step | None:
    dark = re.fullmatch(r"(?:(?:turn on|enable|switch to|go to|use|activate)\s+dark mode|dark mode(?: on)?|"
                        r"turn dark mode on|make it dark|go dark)", t, re.I)
    light = re.fullmatch(r"(?:(?:turn on|enable|switch to|go to|use|activate)\s+light mode|light mode(?: on)?|"
                         r"(?:turn off|disable)\s+dark mode|dark mode off|turn dark mode off|turn light mode on)", t, re.I)
    if dark:
        return Step(say="Dark mode on", tool="set_dark_mode", args={"enabled": True})
    if light:
        return Step(say="Light mode on", tool="set_dark_mode", args={"enabled": False})
    return None


def _timer_clause(t: str) -> Step | None:
    unit = r"(seconds?|secs?|minutes?|mins?|hours?|hrs?)"
    num = r"(\d+(?:\.\d+)?|an?|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|forty five|fifty|sixty|ninety|half an|half a)"
    m = (re.fullmatch(rf"(?:set|start|put on|make|create)?\s*(?:a|an|the)?\s*timer\s+(?:for\s+)?{num}\s*-?\s*{unit}(?:\s+(?:for|called)\s+(.+))?", t, re.I)
         or re.fullmatch(rf"(?:set|start|put on|make|create)?\s*(?:a|an)?\s*{num}\s*-?\s*{unit}\s+timer(?:\s+(?:for|called)\s+(.+))?", t, re.I)
         or re.fullmatch(rf"(?:count down|countdown)\s+(?:from\s+)?{num}\s*{unit}(?:\s+for\s+(.+))?", t, re.I))
    if not m:
        return None
    n = _num(m.group(1))
    if n is None or n <= 0:
        return None
    u = m.group(2).lower()
    minutes = n / 60 if u.startswith("s") else n * 60 if u.startswith("h") else n
    label = (m.group(3) or "").strip()
    args = {"minutes": round(minutes, 3)}
    if label:
        args["label"] = label[0].upper() + label[1:]
    pretty = f"{n:g} {u.rstrip('s') if n == 1 else (u if u.endswith('s') else u + 's')}"
    pretty = pretty.replace("min ", "minute ").replace("mins", "minutes").replace("secs", "seconds").replace("hrs", "hours")
    return Step(say=f"Timer set for {pretty}", tool="set_timer", args=args)


def _music_clause(t: str) -> Step | None:
    pairs = [
        (r"(?:pause|stop)(?: the| my)?(?: music| song| track| playback| spotify| it)?", "pause", "Paused"),
        (r"(?:play|resume|continue)(?: the| my)? (?:music|song|playback|spotify)|play|resume|unpause(?: the music)?|keep playing|play some music", "play", "Playing"),
        (r"(?:next|skip)(?: the| this)?(?: song| track| one)?(?: please)?|play the next (?:song|track)|skip it", "next", "Next track"),
        (r"(?:previous|last|go back(?: to the last)?|back)(?: song| track)?|play the (?:previous|last) (?:song|track)", "previous", "Previous track"),
    ]
    for pat, action, say in pairs:
        if re.fullmatch(pat, t, re.I):
            return Step(say=say, tool="control_music", args={"action": action})
    return None


def _search_clause(t: str) -> Step | None:
    from onyx.tools.web import SITE_NAMES, SITE_SEARCH, site_search_url

    if re.search(r"\b(?:g[ -]?mail|google (?:docs?|tasks?))\b", t, re.I):
        return None
    t = _DEFAULT_BROWSER.sub("", t)
    # The site can come first: "search on YouTube the new trailer", "on YouTube, search the new trailer".
    front = (re.fullmatch(r"(?:search|look up|search up|look)\s+(?:on|in)\s+(?:the\s+)?([\w .]+?)\s+(?:for\s+)?(.+)", t, re.I)
             or re.fullmatch(r"(?:on|in)\s+(?:the\s+)?([\w .]+?),?\s+(?:search|look up|search up|find)\s+(?:for\s+|up\s+)?(.+)", t, re.I))
    if front:
        site = front.group(1).lower().strip()
        if site in SITE_SEARCH or _browser_name(site):
            t = f"search {front.group(2)} on {site}"
    m = re.fullmatch(r"(?:search|google|look up|search up|search for|look for|do a search for|find me)\s+(?:up\s+|for\s+)?(.+)", t, re.I)
    if not m:
        m2 = re.fullmatch(r"(?:youtube|play|watch)\s+(.+?)\s+(?:on|in)\s+youtube", t, re.I)
        if m2:
            return _youtube_play(m2.group(1))
        return None
    rest = m.group(1).strip()
    where = None
    for w in reversed(list(re.finditer(r"\s+(?:on|in|using|with|at|through|via)\s+(?:the\s+)?", rest, re.I))):
        cand = re.sub(r"\s+(?:app|website|site|browser)$", "", rest[w.end():].strip(), flags=re.I).lower()
        if cand in SITE_SEARCH or _browser_name(cand):
            rest, where = rest[: w.start()].strip(), cand
            break
    rest = re.sub(r"^(?:about|on)\s+", "", rest, flags=re.I).strip(" \"'")
    if not rest or len(rest) > 200:
        return None
    if re.match(r"(?:that|this|these|those|it|the (?:error|message|text|thing|page|word)|what (?:i|is)|my selection|the selected)\b", rest, re.I):
        return None  # refers to something on screen: the model reads it first
    if re.search(r"\b(?:and|then)\s+(?:open|play|type|close|quit|set|turn|launch|search|send|write|click|save|tell)\b", rest, re.I):
        return None  # a second instruction hiding inside the query: not something to guess at
    if where and where in SITE_SEARCH and where not in ("google",):
        url = site_search_url(where, rest)
        return Step(say=f"Searching {SITE_NAMES[where]} for {rest}", tool="open_url", args={"url": url})
    browser, note = _installed(_browser_name(where) if where else None)
    args = {"query": rest}
    if browser:
        args["browser"] = browser
    return Step(say=_with_note(note, f"Searching for {rest}" + (f" in {browser.removesuffix(' Browser')}" if browser else "")),
                tool="search_web", args=args)


def _youtube_play(query: str) -> Step:
    query = query.strip(" \"'")

    def play(args: dict) -> str:
        from onyx.tools.web import _open, youtube_results

        urls = youtube_results(args["query"], limit=1)
        if not urls:
            raise RuntimeError(f"YouTube found nothing for {args['query']}.")
        where = _open(urls[0], args.get("browser", ""))
        return f"Playing {args['query']} on YouTube in {where}."
    return Step(say=f"Playing {query} on YouTube", action=play, args={"query": query}, label="youtube")


def _first_result_clause(t: str) -> Step | None:
    m = re.fullmatch(r"(?:play|open|click|watch|start)(?: on)? the (first|1st|top|second|2nd|third|3rd)(?: video| result| one| link| clip)?"
                     r"(?: (?:on|in) (?:the )?(?:list|page|results|youtube))?", t, re.I)
    if not m:
        return None
    index = {"first": 0, "1st": 0, "top": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2}[m.group(1).lower()]

    def play(args: dict) -> str:
        from onyx.tools.web import front_tab, navigate_tab, youtube_results

        tab = front_tab()
        if not tab:
            raise NotHandled()
        app, url = tab
        u = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(u.query)
        q = params.get("search_query", [""])[0] if "youtube.com" in u.netloc else ""
        if not q and re.search(r"(?:^|\.)(?:google\.[a-z.]+|search\.brave\.com|bing\.com|duckduckgo\.com)$", u.netloc):
            q = params.get("q", [""])[0]  # a web search is open: "the first video" means YouTube's, for that query
        if not q:
            raise NotHandled()  # no search on screen: let the model look at the screen
        urls = youtube_results(q, limit=index + 1)
        if len(urls) <= index:
            raise RuntimeError("I couldn't find that video on the page.")
        navigate_tab(app, urls[index])
        return f"Playing the {m.group(1)} video."
    return Step(say=f"Playing the {m.group(1)} video", action=play, label="youtube")


def _open_clause(t: str) -> Step | None:
    from onyx.tools.web import SITES, _check_url

    m = re.fullmatch(r"(?:open|launch|start|run|fire up|bring up|switch to|go to|show me|pull up|load|show|get me)\s+(?:up\s+)?"
                     r"(?:the\s+|my\s+|a\s+)?(.+?)(?:\s+(?:app|application))?(?:\s+(?:in|on|using|with)\s+(?:the\s+)?([\w ]+?))?", t, re.I)
    if not m:
        return None
    x, via = m.group(1).strip().strip("\"'"), (m.group(2) or "").strip()
    if re.fullmatch(r"(?:the\s+|my\s+|a\s+)?(?:web\s+)?(?:default\s+)?browser", via, re.I):
        via = ""  # "on browser", "in my browser": the default browser
    browser = _browser_name(via) if via else None
    if via and not browser:
        # "open notes in a new window" etc.: not something we parse confidently
        return None
    browser, via_note = _installed(browser)
    low = x.lower().removesuffix(" folder").strip()
    if x.lower().endswith(" folder") or low in ("downloads", "documents", "desktop"):
        if low in FOLDERS:
            target = FOLDERS[low]
            return Step(say=f"Opening {target or 'your home folder'}", action=lambda a, target=target: _open_folder(target), label="finder")
    if low in QUICK_SITES:
        args = {"url": QUICK_SITES[low]}
        if browser:
            args["browser"] = browser
        where = f" in {browser.removesuffix(' Browser')}" if browser else ""
        return Step(say=_with_note(via_note, f"Opening {QUICK_NAMES.get(args['url'], x)}{where}"), tool="open_url", args=args)
    if low in SITES or re.fullmatch(r"[\w-]+(\.[\w-]+)*\.(com|org|net|io|ai|dev|app|co|in|edu|gov|me|tv)(/\S*)?", low):
        try:
            _check_url(low)
        except ValueError:
            return None
        args = {"url": low}
        if browser:
            args["browser"] = browser
        from onyx.tools.web import SITE_NAMES

        name = low if "." in low else SITE_NAMES.get(low, low.capitalize())
        where = f" in {browser.removesuffix(' Browser')}" if browser else ""
        return Step(say=_with_note(via_note, f"Opening {name}{where}"), tool="open_url", args=args)
    if browser or len(low.split()) > 4 or not low:
        return None
    from onyx.mac.osa import MacError
    from onyx.tools.apps import resolve_app

    try:
        app, _ = resolve_app(low)
    except (MacError, Exception):
        named = _browser_name(low)
        if named:  # a browser the user doesn't have: use their preferred one (e.g. Brave) and say so
            from onyx.tools.apps import preferred_browser

            try:
                pref, _ = preferred_browser()
            except Exception:
                return None
            short = pref.removesuffix(" Browser")
            return Step(say=f"{named} isn't installed, so opening {short}", tool="open_app", args={"name": pref},
                        note=f"{named} isn't installed")
        return None
    return Step(say=f"Opening {app}", tool="open_app", args={"name": app})


def _open_folder(target: str) -> str:
    import os
    import subprocess

    path = target if target.startswith("/") else os.path.join(os.path.expanduser("~"), target)
    subprocess.run(["open", path], check=True, capture_output=True, timeout=10)
    return f"Opened {target or 'your home folder'}."


def _quit_clause(t: str) -> Step | None:
    m = re.fullmatch(r"(?:close|quit|exit|kill|shut down|shutdown)\s+(?:the\s+)?(.+?)(?:\s+app)?", t, re.I)
    if not m or len(m.group(1).split()) > 3:
        return None
    from onyx.mac.osa import MacError
    from onyx.tools.apps import resolve_app

    try:
        app, _ = resolve_app(m.group(1))
    except (MacError, Exception):
        return None
    return Step(say=f"Quitting {app}", tool="quit_app", args={"name": app})


def _type_clause(t: str) -> Step | None:
    m = re.fullmatch(r"(?:type|write|type out|dictate)\s+(?:out\s+)?(?:the words\s+)?[\"']?(.+?)[\"']?", t, re.I)
    if not m:
        return None
    text = m.group(1).strip()
    if re.match(r"(?:an?|the|my|me|some|this|that)\s+(?:email|note|reply|message|letter|summary|essay|poem|story|post)\b", text, re.I):
        return None  # "write an email to..." is a writing request for the model
    return Step(say="Typing it", tool="type_text", args={"text": text})


def _reminder_clause(t: str) -> Step | None:
    m = re.fullmatch(r"remind me\s+((?:at|in|on|tomorrow|tonight|this|next|today)\b.*?)\s+to\s+(.+)", t, re.I)
    if m:
        when, title = m.group(1), m.group(2)
    else:
        m = re.fullmatch(r"remind me(?: to)?\s+(.+?)\s+((?:at|in|on|by|tomorrow|tonight|this|next|today)\b.*)", t, re.I)
        if not m:
            return None
        title, when = m.group(1), m.group(2)
    from onyx.util.when import parse_when

    try:
        parse_when(when)
    except Exception:
        return None
    title = title.strip()
    return Step(say=f"Reminder set: {title}", tool="create_reminder", args={"title": title[0].upper() + title[1:], "due": when})


_ANOTHER_SONG = re.compile(
    r"(?:play|put on)\s+(?:another(?:\s+(?:song|track|one))?|something else)\s+"
    r"(?:by|from)\s+(?:him|her|them|(?:the\s+)?same artist)(?:\s+on\s+apple music)?", re.I)
_ARTIST_CORRECTION = re.compile(r"(?:actually\s*[, ]\s*)?(?:i meant|make that)\s+(?:by\s+)?([^,;.!?]+)", re.I)


def _song_clause(t: str) -> Step | None:
    """"play Blinding Lights on Apple Music", "play Kesariya by Arijit Singh", "play some lo-fi"."""
    if _ANOTHER_SONG.fullmatch(t):
        return Step(say="Playing another song by the same artist", tool="play_another_by_artist", use_output=True)
    m = re.fullmatch(r"(?:play|put on|start playing|queue up)\s+(?:the\s+song\s+|the\s+track\s+|some\s+)?(.+?)"
                     r"(?:\s+(?:on|in|using|with|from)\s+(?:the\s+)?(?:apple\s+music|music(?:\s+app)?|itunes))?", t, re.I)
    if not m:
        return None
    q = m.group(1).strip(" \"'")
    corrected = re.fullmatch(r"(.+?)\s+by\s+[^,;]+?[\s,—-]+actually\s*[, ]\s*(?:make that\s+)?by\s+([^,;]+)", q, re.I)
    if corrected:
        q = f"{corrected[1].strip()} by {corrected[2].strip()}"
    elif re.search(r"\bactually\b", q, re.I):
        return None
    if re.fullmatch(r"(?:it|that|this|music|a song|songs|something|anything|the (?:next|previous|last|first|second|third)\b.*|"
                    r"(?:the )?(?:first|second|third|top)\b.*|.*\b(?:video|youtube|spotify|browser)\b.*)", q, re.I) or len(q) > 80:
        return None
    q = _context.get().get("music_corrections", {}).get(q.casefold(), q)
    return Step(say=f"Playing {q} in Apple Music", tool="play_song", args={"query": q}, use_output=True)


def _now_playing_clause(t: str) -> Step | None:
    if re.fullmatch(r"(?:what(?:'s| is) (?:this|playing|this song|the song|the track)(?: called)?(?: right now| now)?|"
                    r"what song is (?:this|playing)|which song is (?:this|playing)|who(?:'s| is) singing(?: this)?|name (?:this|the) song)", t, re.I):
        return Step(say="", tool="now_playing", args={})
    return None


def _alarm_clause(t: str) -> Step | None:
    when = r"((?:tomorrow|today|tonight|in|at|on|this|next)?\s*[\w: .]+?)"
    m = (re.fullmatch(rf"(?:set|create|make|put)\s+(?:an?\s+|my\s+|the\s+)?alarm\s+(?:for\s+|at\s+|to\s+|in\s+)?{when}(?:\s+(?:for|called|labell?ed|named)\s+(.+))?", t, re.I)
         or re.fullmatch(rf"wake\s+me(?:\s+up)?\s+((?:at|in|tomorrow|tonight)\b.*)", t, re.I)
         or re.fullmatch(rf"alarm\s+(?:for|at|in)\s+{when}", t, re.I))
    if m:
        when_text = m.group(1).strip()
        if re.match(r"in\b", t.split("alarm")[-1].strip(), re.I) and not when_text.lower().startswith("in"):
            when_text = "in " + when_text
        from onyx.tools.alarms import resolve_time

        try:
            resolve_time(when_text)
        except Exception:
            return None
        args = {"time": when_text}
        if m.lastindex and m.lastindex >= 2 and m.group(2):
            args["label"] = m.group(2).strip().capitalize()
        return Step(say="", tool="set_alarm", args=args)
    if re.fullmatch(r"(?:cancel|delete|remove|clear|turn off|disable)\s+(?:all\s+)?(?:of\s+)?(?:my\s+|the\s+)?alarms?", t, re.I):
        return Step(say="", tool="cancel_alarms", args={})
    if re.fullmatch(r"(?:what|which)\s+alarms?\s+(?:do i have|are set|have i set)|(?:list|show)\s+(?:me\s+)?(?:my\s+)?alarms|any alarms(?: set)?", t, re.I):
        return Step(say="", tool="list_alarms", args={})
    if re.fullmatch(r"(?:stop|turn off|silence|dismiss)\s+(?:the\s+)?(?:alarm|ringing)|i'?m up|stop ringing", t, re.I):
        return Step(say="Alarm stopped", action=lambda a: _alarm_stop(), label="alarm", use_output=True)
    m = re.fullmatch(r"snooze(?:\s+(?:it|the alarm))?(?:\s+for\s+(\d{1,2})\s*(?:minutes?|mins?))?", t, re.I)
    if m:
        minutes = int(m.group(1) or 9)
        return Step(say=f"Snoozed for {minutes} minutes", action=lambda a, n=minutes: _alarm_snooze(n), label="alarm",
                    use_output=True)
    return None


def _alarm_stop() -> str:
    from onyx.tools.alarms import ALARMS

    return "Alarm stopped." if ALARMS.stop() else "No alarm is ringing."


def _alarm_snooze(minutes: int) -> str:
    from onyx.tools.alarms import ALARMS

    if ALARMS.ringing is None:
        return "No alarm is ringing."
    at = ALARMS.snooze(minutes)
    return f"Snoozed until {at:%-I:%M %p}."


# ---------------------------------------------------------------- connectors: email, messages, maps, music

def _on(cid: str) -> bool:
    try:
        from onyx import connectors

        return connectors.enabled(cid)
    except Exception:
        return True


_WEEKDAYS = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|february|march|april|"
                       r"june|july|august|september|october|november|december|i)\b", re.I)


def sentence(text: str) -> str:
    """"we have a meet on sunday" -> "We have a meet on Sunday."""
    t = text.strip().strip("\"'")
    t = _WEEKDAYS.sub(lambda m: m.group(1).capitalize() if m.group(1).lower() != "i" else "I", t)
    t = t[:1].upper() + t[1:]
    return t if t[-1:] in ".!?" else t + "."


def subject_from(message: str) -> str:
    """A short subject from the message: "we have a meet on sunday" -> "Meet on Sunday"."""
    t = message.strip().rstrip(".!?")
    t = re.sub(r"^(?:that\s+|just\s+)?(?:(?:i|we|you|they)(?:'re|'ll|'ve)?\s+(?:have|has|had|am|are|is|will|need|want|"
               r"would like|got|can|should)?\s*(?:to\s+)?)?(?:a|an|the|our|my)?\s*", "", t, flags=re.I)
    words = (t or message).split()
    short = " ".join(words[:7])
    short = _WEEKDAYS.sub(lambda m: m.group(1).capitalize(), short)
    return short[:1].upper() + short[1:] if short else "Hello"


def first_name() -> str:
    import pwd

    try:
        from onyx import settings

        name = settings.get("user_name") or pwd.getpwuid(__import__("os").getuid()).pw_gecos
    except Exception:
        name = ""
    return (name or "").split()[0] if (name or "").split() else ""


def greeting_name(to: str) -> str:
    local = to.split("@")[0] if "@" in to else to
    word = re.split(r"[._\-\d\s]+", local.strip())[0]
    return word.capitalize() if word.isalpha() else ""


def email_body(to: str, message: str) -> str:
    if re.match(r"(?:hi|hey|hello|dear|good (?:morning|afternoon|evening))\b", message.strip(), re.I):
        hi = ""  # the message already greets them
    else:
        hi = f"Hi {greeting_name(to)}," if greeting_name(to) else "Hi,"
    sign = first_name()
    if not hi:
        return f"{sentence(message)}\n\nBest," + (f"\n{sign}" if sign else "")
    sign = first_name()
    return f"{hi}\n\n{sentence(message)}\n\nBest," + (f"\n{sign}" if sign else "")


def _resolve_email(args: dict) -> dict:
    from onyx.tools.contacts import resolve, spoken_email

    to = args.get("to", "")
    addr = spoken_email(to)
    if addr:
        args["to"] = addr
    else:
        try:
            args["to"] = resolve(to, "email")[1]
        except Exception:
            pass  # the tool says what's missing
    args["body"] = email_body(args["to"], args.pop("message", ""))
    return args


_SAYING = r"\s*[,:]?\s+(?:saying|that says|which says|telling (?:him|her|them)|to tell (?:him|her|them)|to say|and say|asking(?: (?:him|her|them))?|that)[:,]?\s+"
_EMAIL = re.compile(
    rf"(send|write|draft|compose|shoot)\s+(?:an?\s+|a\s+quick\s+)?(?:e-?mail|mail|gmail(?:\s+message)?|email message)\s+to\s+(.+?){_SAYING}(.+)|"
    rf"(e-?mail|mail)\s+(.+?){_SAYING}(.+)", re.I | re.S)


_INBOX = re.compile(r"(?:do i have |are there |got )?any (?:new |unread )+(?:e-?mails?|mails?|messages in (?:my )?(?:inbox|gmail))|"
                    r"(?:check|show|read)(?: me)? my (?:e-?mails?|mail|inbox|gmail)|what(?:'s| is) (?:new )?in my (?:inbox|gmail)|"
                    r"(?:show|list)(?: me)? (?:my )?unread (?:e-?mails?|mail)", re.I)


_SUBJECT = re.compile(r"[,;]?\s+(?:with|and)\s+(?:the\s+|a\s+)?subject(?:\s+line)?(?:\s+(?:as|of|being|is))?\s*[:,-]?\s+"
                      r"[\"“']?(?P<subject>.+?)[\"”']?(?=" + _SAYING.replace("\\s*[,:]?", "", 1) + r"|[.!]?$)", re.I | re.S)


def _split_subject(t: str) -> tuple[str, str]:
    """Take a spoken subject out of an email request: "... with subject Test mail saying hi" or
    "... saying hi, with the subject Test mail". Returns the request without it, and the subject."""
    m = _SUBJECT.search(t)
    if not m or not m.group("subject").strip():
        return t, ""
    subject = m.group("subject").strip().rstrip(".,;:\"”' ")
    rest = (t[:m.start()] + (" " + t[m.end("subject"):].lstrip("\"”' ") if m.end("subject") < len(t) else "")).strip()
    rest = re.sub(r"[\"”']\s*$", "", rest)
    return rest, subject[:1].upper() + subject[1:]


def _email_clause(t: str) -> Step | None:
    if _INBOX.fullmatch(t) and _on("gmail"):
        from onyx.tools.workspace import gmail_status

        if gmail_status() == "connected":
            return Step(say="", tool="gmail_unread", args={"limit": 3}, use_output=True)
        return None
    t, subject = _split_subject(t)
    m = _EMAIL.fullmatch(t)
    if not m or not _on("gmail"):
        return None
    verb, to, message = (m.group(1), m.group(2), m.group(3)) if m.group(1) else ("send", m.group(5), m.group(6))
    if not message.strip() or len(to) > 60:
        return None
    send = verb.lower() in ("send", "shoot", "email", "e-mail", "mail")
    args = {"to": to.strip(), "subject": subject or subject_from(message), "message": message.strip()}
    return Step(say="", tool="gmail_send" if send else "gmail_draft", args=args, prepare=_resolve_email, use_output=True)


_MSG = re.compile(
    rf"(?:send\s+(?:an?\s+)?(?:(whats ?app|text)\s+)?(?:message|text)?\s*to|(whats ?app|text|message))\s+(.+?)"
    rf"(?:\s+(?:on|by|via|over|through)\s+(whats ?app))?{_SAYING}(.+)", re.I | re.S)


_MSG_COMMA = re.compile(r"(?:send\s+(?:an?\s+)?)?(whats ?app|text|message)\s+(?:to\s+)?((?:\w+\s?){1,3}?)\s*[,:]\s*(?P<text>\S.*)",
                        re.I | re.S)


def _message_clause(t: str) -> Step | None:
    """"Text Mom, I'm on my way" / "WhatsApp Rahul saying running late": all messages go by WhatsApp."""
    if not _on("whatsapp"):
        return None
    m = _MSG.fullmatch(t)
    c = None if m else _MSG_COMMA.fullmatch(t)
    if c:
        who, text = c.group(2).strip(), c.group("text").strip()
        if not text or re.fullmatch(r"(?:me|it|this|that|the)", who, re.I):
            return None
        return Step(say="", tool="whatsapp_send", args={"to": who, "text": text[:1].upper() + text[1:]}, use_output=True)
    if not m:
        return None
    who, text = m.group(3).strip(), m.group(5).strip()
    if not text or len(who) > 40 or re.search(r"\b(?:mail|email)\b", who, re.I):
        return None
    draft = re.match(r"\s*(?:draft|write)", t, re.I) is not None
    return Step(say="", tool="whatsapp_draft" if draft else "whatsapp_send",
                args={"to": who, "text": text[:1].upper() + text[1:]}, use_output=True)


_MODES = {"walk": "walking", "walking": "walking", "on foot": "walking", "transit": "transit", "train": "transit",
          "bus": "transit", "metro": "transit", "public transport": "transit", "bike": "cycling", "cycling": "cycling",
          "car": "driving", "driving": "driving", "drive": "driving"}


def _maps_clause(t: str) -> Step | None:
    if not _on("maps"):
        return None
    how_re = r"(?:\s+(?:by|on|via)\s+(walk|walking|foot|transit|train|bus|metro|public transport|bike|cycling|car|driving))?"
    lead = r"(?:(?:get|give me|show(?: me)?|find|open)\s+)?(?:the\s+)?(?:directions|route|the way|way|drive|how to get)"
    m = re.fullmatch(lead + r"\s+from\s+(.+?)\s+to\s+(.+?)" + how_re, t, re.I)
    if m:
        origin, dest, how = m.group(1), m.group(2), m.group(3)
    else:
        m = re.fullmatch(lead + r"\s+to\s+(.+?)\s+from\s+(.+?)" + how_re, t, re.I)
        dest, origin, how = (m.group(1), m.group(2), m.group(3)) if m else (None, None, None)
    if m and 0 < len(dest) <= 80 and 0 < len(origin) <= 80:
        return Step(say="", tool="get_directions",
                    args={"destination": dest.strip(), "origin": origin.strip(), "mode": _MODES.get((how or "driving").lower(), "driving")},
                    use_output=True)
    m = re.fullmatch(r"(?:(?:get|give me|show(?: me)?|find)\s+)?(?:the\s+)?(?:directions|route|the way)\s+(?:to|for)\s+(.+?)"
                     r"(?:\s+(?:by|on|via)\s+(walk|walking|foot|transit|train|bus|metro|public transport|bike|cycling|car|driving))?|"
                     r"(?:navigate|take me|drive|walk)\s+to\s+(.+?)|how (?:do i|can i|to) get to\s+(.+?)"
                     r"(?:\s+(?:by|on|via)\s+(walk|walking|foot|transit|train|bus|metro|public transport|bike|cycling|car|driving))?",
                     t, re.I)
    if m:
        dest = (m.group(1) or m.group(3) or m.group(4) or "").strip()
        how = m.group(2) or m.group(5) or ("walk" if t.lower().startswith("walk") else "driving")
        if not dest or len(dest) > 80:
            return None
        return Step(say="", tool="get_directions", args={"destination": dest, "mode": _MODES.get(how.lower(), "driving")},
                    use_output=True)
    m = re.fullmatch(r"(?:find|show(?: me)?|search for|look for|where(?:'s| is| are)(?: the)?(?: nearest| closest)?)\s+"
                     r"(?:an?\s+|some\s+|the\s+)?(?:nearest\s+|closest\s+|good\s+)?(.+?)\s+(?:near me|nearby|around me|around here|close by)", t, re.I)
    if m:
        return Step(say="", tool="search_nearby", args={"query": m.group(1).strip()}, use_output=True)
    m = re.fullmatch(r"(?:show|find|open)\s+(.+?)\s+(?:on|in)\s+(?:the\s+)?(?:apple\s+|google\s+)?maps?", t, re.I)
    if m:
        return Step(say="", tool="show_on_map", args={"place": m.group(1).strip()}, use_output=True)
    return None


def _music_extra_clause(t: str) -> Step | None:
    if not _on("music"):
        return None
    if re.fullmatch(r"(?:turn\s+)?shuffle(?:\s+(?:on|it|this|the music|my music))?(?:\s+on)?|shuffle (?:the )?(?:songs|music)", t, re.I):
        return Step(say="", tool="music_shuffle", args={"on": True}, use_output=True)
    if re.fullmatch(r"(?:turn\s+)?(?:shuffle\s+off|off\s+shuffle)|stop shuffl(?:e|ing)|(?:turn|switch)\s+off\s+shuffle", t, re.I):
        return Step(say="", tool="music_shuffle", args={"on": False}, use_output=True)
    if re.fullmatch(r"(?:repeat|loop)\s+(?:this|this song|the song|it|this track)|put (?:this|it) on repeat", t, re.I):
        return Step(say="", tool="music_repeat", args={"mode": "one"}, use_output=True)
    if re.fullmatch(r"(?:turn\s+)?(?:repeat|loop)\s+off|stop (?:repeating|looping)", t, re.I):
        return Step(say="", tool="music_repeat", args={"mode": "off"}, use_output=True)
    m = re.fullmatch(r"(?:skip|go|jump|fast forward)\s+(?:ahead|forward)?\s*(?:by\s+)?(\d{1,3}|ten|fifteen|twenty|thirty|a few)?\s*(?:seconds|secs)?|"
                     r"(?:rewind|go back|skip back|jump back)\s+(?:by\s+)?(\d{1,3}|ten|fifteen|twenty|thirty|a few)?\s*(?:seconds|secs)", t, re.I)
    if m and re.search(r"ahead|forward|rewind|back", t, re.I):
        words = {"ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "a few": 10}
        raw = (m.group(1) or m.group(2) or "15").lower()
        n = int(words.get(raw, raw)) if str(words.get(raw, raw)).isdigit() else 15
        back = re.search(r"rewind|back", t, re.I) is not None
        return Step(say="", tool="music_seek", args={"seconds": -n if back else n}, use_output=True)
    if re.fullmatch(r"(?:i\s+)?love this(?: song| track)?|(?:favou?rite|star|like)\s+(?:this|this song|this track|the song)|"
                    r"add (?:this|this song|it) to (?:my )?favou?rites", t, re.I):
        return Step(say="", tool="favorite_song", use_output=True)
    m = re.fullmatch(r"play\s+(?:my\s+)?(.+?)\s+playlist|play\s+(?:the\s+|my\s+)?playlist\s+(.+)", t, re.I)
    if m:
        return Step(say="", tool="play_playlist", args={"name": (m.group(1) or m.group(2)).strip()}, use_output=True)
    return None


CLAUSES = [_email_clause, _message_clause, _maps_clause, _music_extra_clause,
           _time_clause, _levels_clause, _mode_clause, _alarm_clause, _timer_clause, _music_clause, _now_playing_clause,
           _first_result_clause, _search_clause, _song_clause, _reminder_clause, _quit_clause, _open_clause]


_BARE_STOP = re.compile(r"(?:ok(?:ay)?\s+)?(?:stop(?:\s+it)?|turn it off|silence|dismiss|enough|i'?m awake)", re.I)
_WRITE_NOTE = re.compile(
    r"(?:open (?:apple )?notes and (?:write|create) a (?:new )?note|"
    r"create a (?:new )?note in (?:apple )?notes) that says[:,]?\s+(\S.*)", re.I | re.S)
_QUICK_SCREEN_OVERVIEW = re.compile(
    r"(?:look at|describe)\s+(?:my|the|this)\s+screen|"
    r"what(?:'s| is)\s+(?:(?:visible|shown)\s+)?on\s+(?:(?:my|the|this)\s+)?screen", re.I)


def _clause(t: str, voice: bool) -> Step | None:
    if not t:
        return None
    if _BARE_STOP.fullmatch(t):
        from onyx.tools.alarms import ALARMS

        if ALARMS.ringing is not None:  # while an alarm rings, a bare "stop" means the alarm, not the music
            return Step(say="Alarm stopped", action=lambda a: _alarm_stop(), label="alarm", use_output=True)
    for fn in CLAUSES + ([_type_clause] if voice else []):
        step = fn(t)
        if step is not None:
            return step
    return None


_SPLIT = re.compile(r",?\s+(?:and then|and also|and|then|after that|and after that)\s+|,\s*(?:then\s+)?|;\s*", re.I)


def _sequence(t: str, voice: bool, depth: int = 0) -> list[Step] | None:
    step = _clause(t, voice)
    if step is not None:
        return [step]
    if depth >= 3:
        return None
    for m in _SPLIT.finditer(t):
        left, right = normalize(t[: m.start()]), normalize(t[m.end():])
        first = _clause(left, voice)
        if first is None:
            continue
        rest = _sequence(right, voice, depth + 1)
        if rest:
            return [first] + rest
    return None


def _merge(steps: list[Step]) -> list[Step]:
    """"Open Chrome and search X on YouTube" -> one step: open the search in Chrome."""
    out: list[Step] = []
    for s in steps:
        prev = out[-1] if out else None
        if prev is not None and prev.tool == "open_app" and prev.args.get("name") == "Music" and s.tool == "play_song":
            out.pop()  # playing a song opens Music anyway
        if (prev is not None and prev.tool == "open_app" and prev.args.get("name") in BROWSERS.values()
                and "browser" not in s.args and (s.tool in ("open_url", "search_web") or "query" in s.args and s.action)):
            browser = prev.args["name"]
            out.pop()
            s.args["browser"] = browser
            s.say = f"{s.say} in {browser.removesuffix(' Browser').removeprefix('Google ')}"
            if prev.note:  # "Open Chrome and search X" without Chrome: it happened in the preferred browser
                s.say = f"{prev.note}, so {s.say[0].lower() + s.say[1:]}"
        out.append(s)
    return out


def parse(text: str, voice: bool = False, context: dict | None = None) -> Plan | None:
    """A plan for the whole request, or None if any part of it needs the model.

    `context` carries what the conversation last adjusted ({"setting": "volume", "steps": 2}),
    so "max it out", "a bit more" or "turn it down" know what "it" is."""
    t = normalize(text)
    if not t or len(t) > 240:
        return None
    if _QUICK_SCREEN_OVERVIEW.fullmatch(t):
        return Plan([Step(say="Looking at your screen", tool="screen_overview", use_output=True)])
    # Match the original so normalization and clause splitting never change dictated content.
    note = _WRITE_NOTE.fullmatch(text.strip())
    if note and any(ch.isalnum() for ch in note[1]):
        return Plan([Step(say="Creating a note", tool="write_note", args={"text": note[1]}, use_output=True)])
    ctx = dict(context or {})
    correction = _ARTIST_CORRECTION.fullmatch(t)
    previous_song = ctx.get("music_query")
    if correction and previous_song and len(correction[1].split()) <= 6:
        title = re.split(r"\s+by\s+", previous_song, maxsplit=1, flags=re.I)[0]
        query = f"{title} by {correction[1].strip()}"
        return Plan([Step(say=f"Playing {query} in Apple Music", tool="play_song",
                          args={"query": query}, use_output=True)],
                    context={"music_correction": previous_song})
    token = _context.set(ctx)
    try:
        steps = _sequence(t, voice)
    finally:
        _context.reset(token)
    if not steps:
        return None
    plan = Plan(_merge(steps))
    plan.context = ctx.get("pending") or {}
    return plan
