"""Rewrite text the way a person would say it, before it goes to the voice.

Neural voices read exactly what they're given, so "17:00" becomes "seventeen
hundred", "+15551234567" becomes "fifteen billion…", and "24°C" stumbles. This
turns written forms into spoken ones.
"""

from __future__ import annotations

import re

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]

_EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF\uFE0F]")
_MD = re.compile(r"[*_`#>|]+")
_URL = re.compile(r"https?://(?:www\.)?([\w.-]+)[^\s]*")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?\b")
_TIME_24 = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b(?!\s*(?:am|pm|AM|PM|a\.m\.|p\.m\.))")
_PHONE = re.compile(r"\+?\d[\d\s().-]{8,}\d")

REPLACEMENTS = [
    (re.compile(r"(\d)\s*°\s*C\b"), r"\1 degrees"),
    (re.compile(r"(\d)\s*°\s*F\b"), r"\1 degrees Fahrenheit"),
    (re.compile(r"(\d)\s*°"), r"\1 degrees"),
    (re.compile(r"(\d)\s*%"), r"\1 percent"),
    (re.compile(r"(\d)\s*km/h\b"), r"\1 kilometers an hour"),
    (re.compile(r"(\d)\s*mph\b"), r"\1 miles an hour"),
    (re.compile(r"(\d)\s*GB\b"), r"\1 gigabytes"),
    (re.compile(r"(\d)\s*MB\b"), r"\1 megabytes"),
    (re.compile(r"(\d)\s*ms\b"), r"\1 milliseconds"),
    (re.compile(r"\be\.g\.", re.I), "for example"),
    (re.compile(r"\bi\.e\.", re.I), "that is"),
    (re.compile(r"\betc\."), "and so on"),
    (re.compile(r"\s*&\s*"), " and "),
    (re.compile(r"\s*(→|->|=>)\s*"), ", then "),
    (re.compile(r"(\d)\s*[x×]\s*(\d)"), r"\1 by \2"),
    (re.compile(r"\s+/\s+"), " or "),
    (re.compile(r"~(\d)"), r"about \1"),
]


def _say_time(h: int, m: int) -> str:
    suffix = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    if m == 0:
        return f"{h12} {suffix}"
    return f"{h12}:{m:02d} {suffix}"


def _iso(m: re.Match) -> str:
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not 1 <= month <= 12:
        return m.group(0)
    out = f"{MONTHS[month - 1]} {day}"
    if m.group(4):
        out += f" at {_say_time(int(m.group(4)), int(m.group(5)))}"
    return out


def _phone(m: re.Match) -> str:
    raw = m.group(0)
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 9 or len(digits) > 15:
        return raw
    # Read as grouped digits, e.g. "plus 1, 5 5 5, 1 2 3, 4 5 6 7".
    lead = "plus " if raw.strip().startswith("+") else ""
    groups = [digits[:-10], digits[-10:-7], digits[-7:-4], digits[-4:]] if len(digits) > 10 else [digits[:-7], digits[-7:-4], digits[-4:]]
    return lead + ", ".join(" ".join(g) for g in groups if g)


def to_speech(text: str) -> str:
    t = _EMOJI.sub("", text)
    t = _URL.sub(lambda m: m.group(1).removeprefix("www."), t)
    t = _MD.sub("", t)
    t = _ISO_DATE.sub(_iso, t)
    t = _PHONE.sub(_phone, t)
    t = _TIME_24.sub(lambda m: _say_time(int(m.group(1)), int(m.group(2))), t)
    for pattern, repl in REPLACEMENTS:
        t = pattern.sub(repl, t)
    t = re.sub(r"\s+", " ", t).strip()
    return t
