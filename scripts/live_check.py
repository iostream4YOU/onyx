"""Live check: drive the running ONYX app like a user and verify what actually happened on the Mac.

    .venv/bin/python scripts/live_check.py            # instant commands (no model needed)
    .venv/bin/python scripts/live_check.py --model    # also questions that use the model

Each request is sent through the onyx:// URL scheme (the same path as Shortcuts/Raycast), the
result is read from ~/.onyx/traces.jsonl, and side effects are checked directly (volume,
brightness, dark mode, running apps, Music's state, alarms). Settings are restored afterwards.
Needs ONYX running. It changes things briefly (volume, brightness, plays a song) and puts them back.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

TRACES = Path.home() / ".onyx" / "traces.jsonl"
APP_LOG = Path.home() / ".onyx" / "app.log"
results: list[tuple[str, bool, str, float]] = []


def osa(script: str) -> str:
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=20).stdout.strip()


def volume() -> int:
    return int(osa("output volume of (get volume settings)") or -1)


def muted() -> bool:
    return osa("output muted of (get volume settings)") == "true"


def brightness() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from onyx.tools.display import brightness as b

    return b()


def dark() -> bool:
    return subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True, text=True).stdout.strip() == "Dark"


def running(app: str) -> bool:
    return subprocess.run(["pgrep", "-x", app], capture_output=True).returncode == 0


def music_state() -> str:
    return osa('tell application "Music" to if it is running then return (player state as text) & "|" & (name of current track)') if running("Music") else "not running"


def ask(text: str, timeout: float = 60) -> dict:
    """Send a request and wait for its trace."""
    start = len(TRACES.read_text().splitlines()) if TRACES.exists() else 0
    subprocess.run(["open", "onyx://ask?q=" + urllib.parse.quote(text)], check=True)
    end = time.time() + timeout
    while time.time() < end:
        lines = TRACES.read_text().splitlines()[start:] if TRACES.exists() else []
        for line in lines:
            r = json.loads(line)
            if r.get("request") == text:
                return r
        time.sleep(0.1)
    return {"request": text, "answer": "(no answer: timed out)", "calls": [], "total_ms": timeout * 1000, "mode": "timeout"}


def check(name: str, text: str, verify=None, fast: bool = True, settle: float = 0.6, timeout: float = 60,
          expect_refusal: bool = False):
    r = ask(text, timeout)
    time.sleep(settle)
    calls_ok = expect_refusal or all(c.get("ok") for c in r.get("calls", []))
    is_fast = str(r.get("mode", "")).endswith("-fast")
    ok, why = calls_ok, ""
    if fast and not is_fast:
        ok, why = False, f"went to the model ({r.get('mode')})"
    if ok and verify is not None:
        try:
            v = verify(r)
            ok, why = (v if isinstance(v, tuple) else (bool(v), ""))
        except Exception as e:
            ok, why = False, f"check failed: {e}"
    if not calls_ok:
        why = why or "a tool failed: " + "; ".join(f"{c['name']}" for c in r.get("calls", []) if not c.get("ok"))
    shown = (r.get("answer", "")[:70] if ok else why) or ""
    results.append((name, ok, shown, r.get("total_ms", 0)))
    mark = "PASS" if ok else "FAIL"
    print(f"  {mark}  {name:<34} {round(r.get('total_ms', 0)):>6} ms  {shown}", flush=True)
    return r


def near(a: int, b: int, tol: int = 2) -> bool:
    return abs(a - b) <= tol


def changed_by(read, steps: float):
    """Check a relative change against the value just before the request (one unit = 1/16)."""
    before = read()
    want = round(before + steps * 100 / 16)
    return lambda r: (near(read(), max(0, min(100, want))), f"{before} -> {read()}, wanted {want}")


def instant() -> None:
    print("Instant commands")
    v0, m0, b0, d0 = volume(), muted(), brightness(), dark()
    calc0 = running("Calculator")
    try:
        check("time", "what time is it", lambda r: r["answer"].startswith("It's"))
        check("date", "what's the date", lambda r: r["answer"].startswith("It's"))
        check("volume absolute", "set the volume to 40", lambda r: (near(volume(), 40), f"volume is {volume()}"))
        check("volume +2 units", "increase the volume by 2 units", changed_by(volume, 2))
        check("follow-up: a bit more", "a bit more", changed_by(volume, 1))
        check("follow-up: turn it down by 3", "turn it down by 3", changed_by(volume, -3))
        check("volume half", "set the volume to half", lambda r: (near(volume(), 50), f"volume is {volume()}"))
        check("mute", "mute", lambda r: (muted(), "not muted"))
        check("unmute", "unmute", lambda r: (not muted(), "still muted"))
        check("brightness absolute", "set brightness to 60", lambda r: (near(brightness(), 60), f"brightness is {brightness()}"))
        check("brightness +2 units", "increase the brightness by 2 units", changed_by(brightness, 2))
        check("dim the screen", "dim the screen", changed_by(brightness, -2))
        check("max it out (brightness)", "max it out", lambda r: (brightness() >= 99, f"brightness is {brightness()}"))
        check("dark mode toggle", "turn off dark mode" if d0 else "turn on dark mode", lambda r: (dark() != d0, "unchanged"), settle=1.2)
        check("dark mode back", "turn on dark mode" if d0 else "turn off dark mode", lambda r: (dark() == d0, "not restored"), settle=1.2)
        if not calc0:
            check("open app", "open calculator", lambda r: (running("Calculator"), "not running"), settle=1.5)
            check("quit app", "quit calculator", lambda r: (not running("Calculator"), "still running"), settle=1.5)
        check("chrome -> brave", "open chrome", lambda r: ("Brave" in r["answer"] and running("Brave Browser"), r["answer"]), settle=1.5)
        check("play a song", "play blinding lights on apple music",
              lambda r: ("playing|Blinding Lights" in music_state(), music_state()), settle=2.5, timeout=40)
        check("what's playing", "what's playing", lambda r: ("Blinding" in r["answer"], r["answer"]))
        check("pause", "pause the music", lambda r: (music_state().startswith("paused"), music_state()))
        check("timer", "set a timer for 6 seconds", lambda r: ("6 seconds" in r["answer"], r["answer"]))
        check("alarm", "set an alarm in 15 seconds for test", lambda r: ("Alarm set" in r["answer"], r["answer"]))
        check("list alarms", "what alarms do i have", lambda r: ("Test" in r["answer"] or "Alarms:" in r["answer"], r["answer"]))
        time.sleep(16)
        rang = "event alarm " in APP_LOG.read_text()[-4000:]
        check("stop the alarm", "stop the alarm", lambda r: (rang and r["answer"] == "Alarm stopped.", f"rang={rang}, {r['answer']}"))
        check("snooze, nothing ringing", "snooze", lambda r: (r["answer"] == "No alarm is ringing.", r["answer"]))
        check("cancel alarms", "cancel my alarms", lambda r: ("alarm" in r["answer"].lower(), r["answer"]))
    finally:
        osa(f"set volume output volume {v0}")
        osa(f"set volume output muted {'true' if m0 else 'false'}")
        from onyx.tools.display import _set_brightness

        _set_brightness(b0)
        if dark() != d0:
            osa(f'tell application "System Events" to tell appearance preferences to set dark mode to {"true" if d0 else "false"}')
        print(f"  restored: volume {volume()} (muted {muted()}), brightness {brightness()}, dark mode {dark()}")


def model() -> None:
    print("Model features")
    check("screen", "what's on my screen right now?", lambda r: (any(c["name"] in ("look_at_screen", "read_screen") and c["ok"] for c in r["calls"]), "screen not read"), fast=False, timeout=120)
    check("weather", "what's the weather in Pune right now?", lambda r: (any(c["name"] == "get_weather" for c in r["calls"]), "no weather tool"), fast=False, timeout=120)
    check("calendar", "what's on my calendar today?", lambda r: (any(c["name"] == "list_events" for c in r["calls"]), "no calendar tool"), fast=False, timeout=120)
    check("remember", "remember that my favourite colour is black", lambda r: (any(c["name"] == "remember" for c in r["calls"]), "not remembered"), fast=False, timeout=120)
    check("recall", "what's my favourite colour?", lambda r: ("black" in r["answer"].lower(), r["answer"][:60]), fast=False, timeout=120)
    check("math", "what's 15 percent of 2400?", lambda r: ("360" in r["answer"], r["answer"][:60]), fast=False, timeout=120)


if __name__ == "__main__":
    instant()
    if "--model" in sys.argv:
        model()
    passed = sum(1 for _, ok, _, _ in results if ok)
    print(f"\n{passed}/{len(results)} passed")
    sys.exit(0 if passed == len(results) else 1)
