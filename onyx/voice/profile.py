"""Your dictation profile: how much ONYX polishes what you say, the style it writes in for each
kind of app, words it must spell your way, and phrases it swaps for text.

Stored in ~/.onyx/settings.json under "dictation":
  polish        none | light | polished
                  none: your words as spoken (spacing and your dictionary/replacements only)
                  light: fillers and spoken corrections removed, punctuation, capitals (default)
                  polished: light, then the local model tidies grammar and flow (falls back to light
                  if the model isn't loaded, so dictation never waits seconds)
  styles        {"personal": "casual", "work": "formal", "email": "formal", "other": "formal"}
                  formal | casual | very_casual | excited
  dictionary    ["ONYX", "Kubernetes", ...]   spelled exactly like this, whatever the case heard
  replacements  [{"from": "my email", "to": "me@example.com"}, ...]

Every dictation is logged to ~/.onyx/dictation.jsonl for the History page.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Callable

from onyx import settings
from onyx.voice.dictation import clean

POLISH = ("none", "light", "polished")
STYLES = ("formal", "casual", "very_casual", "excited")
DEFAULT = {"polish": "light",
           "styles": {"personal": "casual", "work": "formal", "email": "formal", "other": "formal"},
           "dictionary": [], "replacements": []}

PERSONAL = {"Messages", "WhatsApp", "Telegram", "Signal", "Discord", "Instagram", "Messenger", "FaceTime"}
WORK = {"Slack", "Microsoft Teams", "Teams", "Zoom", "Linear", "Notion", "Jira", "Asana", "Lark", "Webex"}
EMAIL = {"Mail", "Microsoft Outlook", "Outlook", "Spark", "Spark Desktop", "Airmail", "Mimestream", "Superhuman"}


def load() -> dict:
    stored = settings.get("dictation") or {}
    prof = {**DEFAULT, **{k: v for k, v in stored.items() if k in DEFAULT}}
    prof["styles"] = {**DEFAULT["styles"], **(stored.get("styles") or {})}
    return prof


def save(key: str, value) -> dict:
    prof = load()
    if key == "polish" and value not in POLISH:
        raise ValueError(f"polish must be one of {POLISH}")
    if key == "styles":
        value = {k: v for k, v in dict(value).items() if k in DEFAULT["styles"] and v in STYLES}
        value = {**prof["styles"], **value}
    if key == "dictionary":
        value = list(dict.fromkeys(w.strip() for w in value if str(w).strip()))[:500]
    if key == "replacements":
        value = [{"from": str(r["from"]).strip(), "to": str(r["to"])} for r in value
                 if str(r.get("from", "")).strip()][:500]
    if key not in DEFAULT:
        raise KeyError(key)
    prof[key] = value
    settings.save("dictation", prof)
    return prof


def destination(app: str, window_title: str = "") -> str:
    """personal | work | email | other, from the app you're dictating into."""
    if app in PERSONAL:
        return "personal"
    if app in WORK:
        return "work"
    if app in EMAIL or re.search(r"\b(?:gmail|inbox|outlook)\b", window_title, re.I):
        return "email"
    return "other"


def apply_words(text: str, prof: dict) -> str:
    for r in prof.get("replacements", []):
        text = re.sub(rf"(?<!\w){re.escape(r['from'])}(?!\w)", lambda m, to=r["to"]: to, text, flags=re.I)
    for word in prof.get("dictionary", []):
        text = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", lambda m, w=word: w, text, flags=re.I)
    return text


def style(text: str, how: str) -> str:
    if not text or how == "formal":
        return text
    multi = len(re.findall(r"[.!?](?:\s|$)", text)) > 1 or "\n" in text
    if how == "casual":
        return text if multi else re.sub(r"\.$", "", text)
    if how == "very_casual":
        t = re.sub(r"\.(?=\s|$)", "", text)
        return t[:1].lower() + t[1:] if not re.match(r"I\b|[A-Z]{2}", t) else t
    if how == "excited":
        return re.sub(r"\.$", "!", text) if text.endswith(".") else (text if text[-1:] in "!?" else text + "!")
    return text


_POLISH_PROMPT = ("You tidy dictated text. Fix grammar, punctuation and flow, keep the meaning, the language and "
                  "the speaker's words wherever they work. Don't add anything, don't answer questions in it, don't "
                  "use quotes. Reply with the text only.")


def process(raw: str, app: str = "", window_title: str = "", polisher: Callable[[str], str] | None = None) -> dict:
    """Turn what was heard into what gets typed. Returns {"text", "destination", "style", "polish"}."""
    prof = load()
    level = prof["polish"]
    dest = destination(app, window_title)
    how = prof["styles"].get(dest, "formal")
    if level == "none":
        text = " ".join(raw.split())
    else:
        text = clean(raw)
        if level == "polished" and polisher is not None and len(text.split()) >= 4:
            try:
                tidy = polisher(text).strip()
                if tidy and len(tidy) < len(text) * 1.6 + 20:  # never let the model run on
                    text = tidy
            except Exception:
                pass
    text = apply_words(text, prof)
    if level != "none":
        text = style(text, how)
    return {"text": text, "destination": dest, "style": how, "polish": level}


def llm_polisher(llm) -> Callable[[str], str] | None:
    """A polisher using the already-loaded model, or None if the model isn't loaded yet."""
    if llm is None or not getattr(llm, "loaded", True):
        return None

    def run(text: str) -> str:
        raw, _ = llm.generate([{"role": "system", "content": _POLISH_PROMPT}, {"role": "user", "content": text}], [])
        return re.sub(r"<[^>]+>", "", raw).strip()

    return run


def _log_path() -> Path:
    return Path(os.environ.get("ONYX_HOME", Path.home() / ".onyx")) / "dictation.jsonl"


def log(raw: str, result: dict, app: str, ok: bool, ms: float) -> None:
    entry = {"ts": time.time(), "app": app, "raw": raw, "text": result.get("text", ""), "ok": ok,
             "ms": round(ms), "words": len(result.get("text", "").split()), "style": result.get("style", ""),
             "polish": result.get("polish", "")}
    p = _log_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def history(limit: int = 200) -> list[dict]:
    try:
        lines = _log_path().read_text().splitlines()[-limit:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out
