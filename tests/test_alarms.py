"""Alarms: times, persistence, ringing, snooze and undo."""

import datetime as dt
import time

from onyx.tools.alarms import Alarms, resolve_time

NOW = dt.datetime(2026, 11, 29, 15, 30)


def test_times_resolve_to_the_next_such_moment():
    assert resolve_time("7am", NOW) == dt.datetime(2026, 11, 30, 7, 0)       # this morning has passed
    assert resolve_time("6:30 pm", NOW) == dt.datetime(2026, 11, 29, 18, 30)
    assert resolve_time("in 20 minutes", NOW) == dt.datetime(2026, 11, 29, 15, 50)
    assert resolve_time("in 1 minute", NOW.replace(second=40)) == dt.datetime(2026, 11, 29, 15, 31, 40)  # not rounded down
    assert resolve_time("tomorrow at 9", NOW) == dt.datetime(2026, 11, 30, 9, 0)
    assert resolve_time("7", NOW) == dt.datetime(2026, 11, 29, 19, 0)         # "7" at 3:30 pm: this evening


def test_spoken_number_words_are_understood():
    assert resolve_time("in ten seconds", NOW) == dt.datetime(2026, 11, 29, 15, 30, 10)
    assert resolve_time("in forty five minutes", NOW) == dt.datetime(2026, 11, 29, 16, 15)
    assert resolve_time("at seven am", NOW) == dt.datetime(2026, 11, 30, 7, 0)


def test_alarm_rings_saves_and_cancels(sandbox, monkeypatch):
    monkeypatch.setattr("onyx.tools.alarms.subprocess.run", lambda *a, **k: None)  # no sound in tests
    a = Alarms()
    rang = []
    a.on_ring = rang.append
    aid = a.add(dt.datetime.now() + dt.timedelta(seconds=0.3), "Tea")
    assert a.path.exists() and "Tea" in a.path.read_text()
    time.sleep(0.6)
    assert rang and rang[0]["id"] == aid and rang[0]["label"] == "Tea"
    assert a.stop() is True and a.upcoming() == []
    later = a.add(dt.datetime.now() + dt.timedelta(hours=1))
    assert [x["id"] for x in a.upcoming()] == [later]
    assert a.cancel() == 1 and a.upcoming() == []


def test_saved_alarms_come_back_after_a_restart(sandbox):
    a = Alarms()
    a.add(dt.datetime.now() + dt.timedelta(hours=2), "Gym")
    b = Alarms()
    b.load()
    assert [x["label"] for x in b.upcoming()] == ["Gym"]
    b.cancel()


def test_snooze_rings_again_later(sandbox, monkeypatch):
    monkeypatch.setattr("onyx.tools.alarms.subprocess.run", lambda *a, **k: None)
    a = Alarms()
    at = a.snooze(9)
    assert abs((at - dt.datetime.now()).total_seconds() - 540) < 5 and len(a.upcoming()) == 1
    a.cancel()


def test_snooze_with_nothing_ringing_does_not_create_an_alarm(sandbox):
    from onyx.agent import fastpath
    from onyx.tools.alarms import ALARMS

    before = len(ALARMS.upcoming())
    step = fastpath.parse("snooze").steps[0]
    assert step.action({}) == "No alarm is ringing." and len(ALARMS.upcoming()) == before
