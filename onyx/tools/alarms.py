"""Alarms that ring in the notch.

macOS's Clock app only takes new alarms through a Shortcut you'd have to build yourself,
so ONYX keeps its own: they're saved to ~/.onyx/alarms.json (so they survive a restart),
ring with a sound and a card in the notch with Snooze and Stop, and give up after a minute.
They ring while ONYX is running.
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import threading
import uuid
from typing import Callable

from onyx.config import get_config
from onyx.safety.journal import undo_handler
from onyx.tools.registry import Risk, ToolOutput, tool
from onyx.util.when import parse_when

SNOOZE_MIN = 9
RING_FOR_S = 60
SOUND = "/System/Library/Sounds/Glass.aiff"


class Alarms:
    def __init__(self) -> None:
        self._timers: dict[str, threading.Timer] = {}
        self.alarms: dict[str, dict] = {}
        self.ringing: str | None = None
        self._stop_ring = threading.Event()
        self.on_ring: Callable[[dict], None] = lambda a: None
        self.on_change: Callable[[list[dict]], None] = lambda lst: None
        self._lock = threading.Lock()
        self._loaded = False

    @property
    def path(self):
        return get_config().data_dir / "alarms.json"

    def load(self) -> None:
        """Re-arm saved alarms (called when the engine starts)."""
        if self._loaded:
            return
        self._loaded = True
        try:
            saved = json.loads(self.path.read_text())
        except Exception:
            saved = []
        now = dt.datetime.now()
        for a in saved:
            at = dt.datetime.fromisoformat(a["at"])
            if at > now - dt.timedelta(minutes=1):
                self._arm(a["id"], at, a.get("label", "Alarm"), save=False)
        self._save()

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps([{"id": i, "at": a["at"].isoformat(), "label": a["label"]}
                                             for i, a in sorted(self.alarms.items(), key=lambda kv: kv[1]["at"])], indent=1))
        except Exception:
            pass
        self.on_change(self.upcoming())

    def upcoming(self) -> list[dict]:
        return [{"id": i, "at": a["at"].isoformat(), "label": a["label"], "epoch": a["at"].timestamp()}
                for i, a in sorted(self.alarms.items(), key=lambda kv: kv[1]["at"])]

    def _arm(self, aid: str, at: dt.datetime, label: str, save: bool = True) -> None:
        with self._lock:
            delay = max(0.0, (at - dt.datetime.now()).total_seconds())
            t = threading.Timer(delay, self._fire, args=(aid,))
            t.daemon = True
            self._timers[aid] = t
            self.alarms[aid] = {"at": at, "label": label}
            t.start()
        if save:
            self._save()

    def add(self, at: dt.datetime, label: str = "Alarm") -> str:
        aid = uuid.uuid4().hex[:8]
        self._arm(aid, at, label)
        return aid

    def cancel(self, aid: str | None = None) -> int:
        """Cancel one alarm (by id) or all of them. Returns how many were cancelled."""
        with self._lock:
            ids = [aid] if aid else list(self.alarms)
            n = 0
            for i in ids:
                t = self._timers.pop(i, None)
                if t:
                    t.cancel()
                if self.alarms.pop(i, None) is not None:
                    n += 1
        self._save()
        return n

    def _fire(self, aid: str) -> None:
        a = self.alarms.pop(aid, None)
        self._timers.pop(aid, None)
        if a is None:
            return
        self._save()
        self.ringing = aid
        self._stop_ring.clear()
        self.on_ring({"id": aid, "label": a["label"], "at": a["at"].strftime("%-I:%M %p")})
        threading.Thread(target=self._ring, args=(a,), daemon=True).start()

    def _ring(self, a: dict) -> None:
        end = dt.datetime.now() + dt.timedelta(seconds=RING_FOR_S)
        while not self._stop_ring.is_set() and dt.datetime.now() < end:
            subprocess.run(["afplay", SOUND], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._stop_ring.wait(0.4)
        self.ringing = None

    def stop(self) -> bool:
        was = self.ringing is not None
        self._stop_ring.set()
        self.ringing = None
        return was

    def snooze(self, minutes: int = SNOOZE_MIN, label: str = "Alarm") -> dt.datetime:
        self.stop()
        at = dt.datetime.now() + dt.timedelta(minutes=minutes)
        self.add(at, label)
        return at


ALARMS = Alarms()


_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                 "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
                 "forty five": 45, "forty-five": 45, "fifty": 50, "sixty": 60, "ninety": 90}


def resolve_time(when: str, now: dt.datetime | None = None) -> dt.datetime:
    """"7am", "6:30", "tomorrow at 9", "in 20 minutes" -> the next such moment (today's 7 am, if it's passed, is tomorrow)."""
    import re

    now = now or dt.datetime.now()
    # Speech recognition sometimes writes numbers as words ("in ten seconds", "at seven am").
    text = re.sub(rf"\b({'|'.join(sorted(_NUMBER_WORDS, key=len, reverse=True))})\b",
                  lambda m: str(_NUMBER_WORDS[m.group(1).lower()]), when.strip(), flags=re.I)
    bare = text.lower().removeprefix("at ").strip()
    if bare.isdigit():  # "7" alone: the next 7 o'clock, morning or evening
        text = f"at {bare}"

    rel = re.fullmatch(r"in\s+(an?|\d+(?:\.\d+)?)\s*(second|sec|minute|min|hour|hr)s?", bare)
    if rel:  # "in 20 minutes": exactly that long from now, to the second
        n = 1.0 if rel.group(1) in ("a", "an") else float(rel.group(1))
        unit = 1 if rel.group(2).startswith("s") else 3600 if rel.group(2).startswith("h") else 60
        return (now + dt.timedelta(seconds=n * unit)).replace(microsecond=0)
    at = parse_when(text, now)
    if at <= now:
        at += dt.timedelta(days=1)
    return at.replace(second=0, microsecond=0)


def _say_time(at: dt.datetime, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    day = "today" if at.date() == now.date() else "tomorrow" if at.date() == (now + dt.timedelta(days=1)).date() else at.strftime("%A")
    return f"{at:%-I:%M %p} {day}"


@tool(Risk.CHANGE, hidden=True)
def set_alarm(time: str, label: str = "Alarm") -> ToolOutput:
    """Set an alarm that rings (sound and a card in the notch, with Snooze and Stop).

    Args:
        time: When, e.g. "7am", "6:30 pm", "tomorrow at 9", "in 20 minutes".
        label: What it's for, e.g. "Gym".
    """
    at = resolve_time(time)
    aid = ALARMS.add(at, label or "Alarm")
    return ToolOutput(f"Alarm set for {_say_time(at)}.", undo={"kind": "cancel_alarm", "id": aid},
                      summary=f"Alarm {at:%H:%M}")


@tool(Risk.CHANGE, hidden=True)
def cancel_alarms() -> str:
    """Cancel all upcoming alarms."""
    n = ALARMS.cancel()
    return f"Cancelled {n} alarm{'s' if n != 1 else ''}." if n else "There are no alarms set."


@tool(hidden=True)
def list_alarms() -> str:
    """List the alarms that are set."""
    items = ALARMS.upcoming()
    if not items:
        return "No alarms are set."
    return "Alarms: " + "; ".join(f"{_say_time(dt.datetime.fromisoformat(a['at']))}" + (f" ({a['label']})" if a["label"] != "Alarm" else "")
                                   for a in items)


@undo_handler("cancel_alarm")
def _undo_alarm(r: dict) -> str:
    return "Alarm cancelled." if ALARMS.cancel(r["id"]) else "That alarm is already gone."
