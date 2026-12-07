import pytest

from onyx import hub, settings
from onyx.voice import profile


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ONYX_HOME", str(tmp_path))
    yield tmp_path


def test_defaults_and_validation():
    p = profile.load()
    assert p["polish"] == "light" and p["styles"]["personal"] == "casual"
    with pytest.raises(ValueError):
        profile.save("polish", "extreme")
    with pytest.raises(KeyError):
        profile.save("nope", 1)
    profile.save("styles", {"email": "excited", "bogus": "formal", "work": "shouting"})
    assert profile.load()["styles"] == {"personal": "casual", "work": "formal", "email": "excited", "other": "formal"}


def test_destination_by_app():
    assert profile.destination("WhatsApp") == "personal"
    assert profile.destination("Slack") == "work"
    assert profile.destination("Mail") == "email"
    assert profile.destination("Brave Browser", "Inbox (3) - Gmail") == "email"
    assert profile.destination("TextEdit") == "other"


def test_light_polish_cleans_and_applies_words_and_style():
    profile.save("dictionary", ["ONYX", "Kubernetes"])
    profile.save("replacements", [{"from": "my portfolio link", "to": "rishi.dev"}])
    out = profile.process("um so onyx deploys to kubernetes, check my portfolio link", app="Messages")
    assert out["text"] == "So ONYX deploys to Kubernetes, check rishi.dev"  # casual: no final period
    assert out["destination"] == "personal" and out["polish"] == "light"


def test_styles():
    assert profile.style("See you at six.", "formal") == "See you at six."
    assert profile.style("See you at six.", "casual") == "See you at six"
    assert profile.style("See you at six.", "very_casual") == "see you at six"
    assert profile.style("I'm in.", "very_casual") == "I'm in"
    assert profile.style("See you at six.", "excited") == "See you at six!"
    assert profile.style("One. Two.", "casual") == "One. Two."


def test_none_keeps_words_but_applies_dictionary():
    profile.save("polish", "none")
    profile.save("dictionary", ["ONYX"])
    assert profile.process("um  onyx is   great", app="TextEdit")["text"] == "um ONYX is great"


def test_polished_uses_model_and_guards_runaway():
    profile.save("polish", "polished")
    out = profile.process("so me and him goes to the store yesterday", app="TextEdit",
                          polisher=lambda t: "He and I went to the store yesterday.")
    assert out["text"] == "He and I went to the store yesterday."
    out = profile.process("so me and him goes to the store", app="TextEdit", polisher=lambda t: "x" * 500)
    assert "x" * 50 not in out["text"]
    out = profile.process("so me and him goes to the store", app="TextEdit", polisher=None)
    assert out["text"].startswith("So me and him")


def test_log_and_history(home):
    profile.log("um hi there", {"text": "Hi there", "style": "casual", "polish": "light"}, "Notes", True, 3.2)
    [h] = profile.history()
    assert h["words"] == 2 and h["app"] == "Notes" and h["text"] == "Hi there"


def test_overview_stats_and_merged_history():
    now = 1_800_000_000
    traces = [{"ts": now - 10, "request": "volume 30", "answer": "Volume 30.", "total_ms": 40, "mode": "notch-ptt-fast",
               "calls": [{"name": "set_volume", "ok": True}]},
              {"ts": now - 5, "request": "what is 2+2", "answer": "4", "total_ms": 3000, "mode": "notch-typed",
               "llm": [{"prompt_tokens": 900}]},
              # a leftover from a test with a stand-in model: no instant path, no tokens. Not counted.
              {"ts": now - 3, "request": "text +1555 hi", "answer": "Sent.", "total_ms": 10, "mode": "notch-typed",
               "llm": [{"prompt_tokens": 0}]}]
    dictations = [{"ts": now - 7, "raw": "um hi", "text": "Hi", "words": 150, "ok": True, "app": "Notes", "ms": 3}]
    o = hub.overview(traces, dictations, now=now)
    s = o["stats"]
    assert s["requests"] == 2 and s["instant"] == 1 and s["instant_share"] == 50
    assert s["instant_ms"] == 40 and s["model_ms"] == 3000 and s["words"] == 150 and s["minutes_saved"] == 3
    assert [r["kind"] for r in o["history"]] == ["agent", "dictation", "agent"]
    assert o["history"][2]["tools"] == ["set_volume"] and o["history"][2]["fast"]
