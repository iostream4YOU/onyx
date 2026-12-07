"""Look people up in the Contacts app, so "text Alex" or "email Mom" reach the right address.

The lookup goes through AppleScript, so macOS asks once whether ONYX may use Contacts.
That prompt is the user's to answer; until they allow it, lookups fail with a clear fix.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field

from onyx.mac.osa import MacError, applescript, q
from onyx.tools.registry import Risk, tool

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SPOKEN_AT = re.compile(r"\s+(?:at|@)\s+", re.I)
_SPOKEN_DOT = re.compile(r"\s+(?:dot|\.)\s+", re.I)


@dataclass
class Person:
    name: str
    phones: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)


def spoken_email(text: str) -> str | None:
    """"alex at xyz dot mail" -> "alex@xyz.mail". None when it isn't an address."""
    t = text.strip().strip(".,").lower()
    if EMAIL.match(t.replace(" ", "")) and " " not in t.strip():
        return t
    t = _SPOKEN_AT.sub("@", t)
    t = _SPOKEN_DOT.sub(".", t)
    t = re.sub(r"\s+(?:underscore)\s+", "_", t)
    t = re.sub(r"\s+(?:dash|hyphen)\s+", "-", t)
    t = t.replace(" ", "")
    return t if EMAIL.match(t) else None


def phone_digits(number: str) -> str:
    """A number WhatsApp accepts: digits only, with the country code. Local numbers get this Mac's region code."""
    raw = number.strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+") or raw.startswith("00"):
        return digits.removeprefix("00")
    code = _region_code()
    if digits.startswith("0"):
        digits = digits.lstrip("0")
    if code and len(digits) <= 10:
        return code + digits
    return digits


def _region_code() -> str:
    codes = {"IN": "91", "US": "1", "CA": "1", "GB": "44", "AU": "61", "DE": "49", "FR": "33", "AE": "971",
             "SG": "65", "JP": "81", "ES": "34", "IT": "39", "NL": "31", "BR": "55", "MX": "52"}
    try:
        locale = subprocess.run(["defaults", "read", "-g", "AppleLocale"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    m = re.search(r"rg=([a-z]{2})", locale, re.I) or re.search(r"_([A-Z]{2})\b", locale)
    return codes.get(m.group(1).upper(), "") if m else ""


def lookup(name: str, limit: int = 5) -> list[Person]:
    """People whose name or nickname matches, best match first."""
    name = name.strip()
    if not name:
        return []
    script = f"""
    tell application "Contacts"
        set out to ""
        set found to (every person whose name contains {q(name)} or nickname is {q(name)})
        repeat with p in found
            set out to out & "N:" & (name of p) & linefeed
            repeat with ph in phones of p
                set out to out & "P:" & (value of ph) & linefeed
            end repeat
            repeat with em in emails of p
                set out to out & "E:" & (value of em) & linefeed
            end repeat
        end repeat
        return out
    end tell"""
    out = applescript(script, timeout=12)
    people: list[Person] = []
    for line in out.splitlines():
        kind, _, value = line.partition(":")
        if kind == "N":
            people.append(Person(value.strip()))
        elif people and kind == "P" and value.strip():
            people[-1].phones.append(value.strip())
        elif people and kind == "E" and value.strip():
            people[-1].emails.append(value.strip())
    key = name.casefold()
    people.sort(key=lambda p: (p.name.casefold() != key, not p.name.casefold().startswith(key), len(p.name)))
    return people[:limit]


def resolve(who: str, want: str) -> tuple[str, str]:
    """(display name, address) for "Alex", "+91 98...", "alex@x.com" or "alex at x dot com".

    `want` is "phone" or "email". Raises MacError with a readable reason if nothing fits."""
    who = who.strip()
    if want == "email":
        addr = spoken_email(who)
        if addr:
            return addr, addr
    elif re.fullmatch(r"\+?[\d\s().-]{6,}", who):
        return who, who
    people = lookup(who)
    for p in people:
        values = p.phones if want == "phone" else p.emails
        if values:
            return p.name, values[0]
    if people:
        raise MacError(f"{people[0].name} has no {'phone number' if want == 'phone' else 'email address'} in Contacts.")
    raise MacError(f"I couldn't find {who} in Contacts.")


@tool(Risk.READ, hidden=True)
def find_contact(name: str) -> str:
    """Look someone up in Contacts and return their phone numbers and email addresses.

    Args:
        name: The person's name or nickname, e.g. "Alex" or "Mom".
    """
    people = lookup(name)
    if not people:
        return f"No contact matches {name}."
    lines = []
    for p in people:
        parts = [p.name] + [f"phone {x}" for x in p.phones] + [f"email {x}" for x in p.emails]
        lines.append(" · ".join(parts))
    return "\n".join(lines)
