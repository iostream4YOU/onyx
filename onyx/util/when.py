"""Turn the date strings small models produce into datetimes.

A 4B model is unreliable at date arithmetic ("next Tuesday" -> ISO date), so
tools accept either ISO 8601 or everyday phrases and do the arithmetic here.
"""

from __future__ import annotations

import datetime as dt
import re

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]
PARTS = {"morning": 9, "noon": 12, "midday": 12, "afternoon": 15, "evening": 18, "tonight": 20, "night": 20, "midnight": 0}


def _time_of(text: str) -> tuple[int, int] | None:
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)\b", text)
    if m:
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        pm = m.group(3).startswith("p")
        if h == 12:
            h = 0
        return (h + 12 if pm else h), mi
    m = re.search(r"\b(?:at\s+)?([01]?\d|2[0-3]):([0-5]\d)\b", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"\bat\s+(\d{1,2})\b(?!\s*(?:minutes?|hours?|days?))", text)
    if m:
        h = int(m.group(1))
        # "at 5" with no am/pm: assume the next sensible occurrence (daytime).
        return (h + 12 if 1 <= h <= 7 else h), 0
    for word, h in PARTS.items():
        if re.search(rf"\b{word}\b", text):
            return h, 0
    return None


def parse_when(text: str, now: dt.datetime | None = None) -> dt.datetime:
    now = now or dt.datetime.now()
    s = text.strip().lower()
    if not s:
        raise ValueError("empty date")

    # ISO 8601 first.
    iso = s.upper().replace(" ", "T", 1) if re.match(r"^\d{4}-\d{2}-\d{2}[ t]\d", s) else s.upper()
    try:
        d = dt.datetime.fromisoformat(iso.rstrip("Z"))
        if d.tzinfo is not None:
            d = d.astimezone().replace(tzinfo=None)
        if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
            d = d.replace(hour=9)
        return d
    except ValueError:
        pass

    m = re.search(r"\bin\s+(an?|\d+(?:\.\d+)?)\s*(minute|min|hour|hr|day|week)s?\b", s)
    if m:
        n = 1.0 if m.group(1) in ("a", "an") else float(m.group(1))
        unit = {"minute": "minutes", "min": "minutes", "hour": "hours", "hr": "hours", "day": "days", "week": "weeks"}[m.group(2)]
        return (now + dt.timedelta(**{unit: n})).replace(second=0, microsecond=0)

    day: dt.date | None = None
    if "day after tomorrow" in s:
        day = now.date() + dt.timedelta(days=2)
    elif "tomorrow" in s:
        day = now.date() + dt.timedelta(days=1)
    elif re.search(r"\b(today|tonight|this (morning|afternoon|evening))\b", s):
        day = now.date()
    else:
        for i, name in enumerate(WEEKDAYS):
            if re.search(rf"\b{name}\b", s):
                delta = (i - now.weekday()) % 7
                if delta == 0 or re.search(rf"\bnext {name}\b", s):
                    delta = delta or 7
                day = now.date() + dt.timedelta(days=delta)
                break
    if day is None:
        for i, name in enumerate(MONTHS):
            m = re.search(rf"\b{name[:3]}[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", s) or re.search(
                rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{name[:3]}[a-z]*\b", s
            )
            if m:
                year = now.year
                cand = dt.date(year, i + 1, int(m.group(1)))
                if cand < now.date():
                    cand = dt.date(year + 1, i + 1, int(m.group(1)))
                day = cand
                break

    tm = _time_of(s)
    if day is None and tm is None:
        raise ValueError(f"couldn't understand the date '{text}'. Use ISO like 2026-11-28T17:00")
    if day is None:
        cand = now.replace(hour=tm[0], minute=tm[1], second=0, microsecond=0)
        return cand if cand > now else cand + dt.timedelta(days=1)
    h, mi = tm if tm else (9, 0)
    return dt.datetime.combine(day, dt.time(h, mi))


def say_when(d: dt.datetime, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    t = d.strftime("%-I:%M %p").replace(":00 ", " ")
    if d.date() == now.date():
        return f"today at {t}"
    if d.date() == now.date() + dt.timedelta(days=1):
        return f"tomorrow at {t}"
    if 0 < (d.date() - now.date()).days < 7:
        return f"{d.strftime('%A')} at {t}"
    return f"{d.strftime('%A %-d %B')} at {t}"
