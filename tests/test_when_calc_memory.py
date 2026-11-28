import datetime as dt

import pytest

from onyx.memory.store import MemoryStore
from onyx.tools.system import safe_eval
from onyx.util.when import parse_when
from onyx.voice.asr import strip_wake_word

NOW = dt.datetime(2026, 11, 28, 14, 0)  # a Saturday


@pytest.mark.parametrize(
    "text,expected",
    [
        ("2026-11-29T15:00", dt.datetime(2026, 11, 29, 15, 0)),
        ("2026-12-03", dt.datetime(2026, 12, 3, 9, 0)),
        ("tomorrow 5pm", dt.datetime(2026, 11, 29, 17, 0)),
        ("tomorrow at 5:30 pm", dt.datetime(2026, 11, 29, 17, 30)),
        ("in 2 hours", dt.datetime(2026, 11, 28, 16, 0)),
        ("in 10 minutes", dt.datetime(2026, 11, 28, 14, 10)),
        ("monday at 10am", dt.datetime(2026, 11, 30, 10, 0)),
        ("next saturday 9am", dt.datetime(2026, 12, 5, 9, 0)),
        ("tonight", dt.datetime(2026, 11, 28, 20, 0)),
        ("11am", dt.datetime(2026, 11, 29, 11, 0)),  # already passed today -> tomorrow
        ("december 3 at noon", dt.datetime(2026, 12, 3, 12, 0)),
        ("3rd january 8am", dt.datetime(2027, 1, 3, 8, 0)),
        ("day after tomorrow at 17:00", dt.datetime(2026, 11, 30, 17, 0)),
    ],
)
def test_parse_when(text, expected):
    assert parse_when(text, NOW) == expected


def test_parse_when_rejects_nonsense():
    with pytest.raises(ValueError):
        parse_when("whenever", NOW)


def test_calculator():
    assert safe_eval("18% of 2450") == pytest.approx(441)
    assert safe_eval("(3.5*12)/7") == pytest.approx(6)
    assert safe_eval("2^10") == 1024
    with pytest.raises(ValueError):
        safe_eval("__import__('os').system('ls')")


def test_memory(tmp_path):
    m = MemoryStore(tmp_path / "m.db")
    a = m.add("The user's sister is called Priya.")
    m.add("The user likes oat milk in coffee.")
    assert m.relevant("what's my sister's name?") == ["The user's sister is called Priya."]
    assert "oat" in m.relevant("order my usual coffee")[0]
    m.set_deleted(a, True)
    assert m.relevant("sister") == []


def test_wake_word():
    ww = ["onyx", "hey onyx"]
    assert strip_wake_word("Onyx, open Spotify.", ww) == "open Spotify."
    assert strip_wake_word("Hey Onix what's the weather", ww) == "what's the weather"
    assert strip_wake_word("On X, open notes", ww) == "open notes"
    assert strip_wake_word("I was telling Onyx about it", ww) is None
    assert strip_wake_word("Onyx.", ww) == ""
