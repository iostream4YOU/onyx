import io
import json
import threading
import time

from onyx.agent.loop import Agent
from onyx.llm.fake import ScriptedLLM
from onyx.server import Server
from onyx.tools import load_all


def call(_tool, **args):
    return f"<tool_call>{json.dumps({'name': _tool, 'arguments': args})}</tool_call>"


def events(buf):
    return [json.loads(l) for l in buf.getvalue().splitlines()]


def make(script, mocks=None):
    buf = io.StringIO()
    s = Server(buf)
    s.speak = False
    s.agent = Agent(ScriptedLLM(script), load_all(), confirm=s.confirm, mocks=mocks or {})
    return s, buf


def test_typed_request_streams_tools_and_answer():
    s, buf = make([call("calculate", expression="18% of 2450"), "That's 441."])
    s.run_request("what's 18% of 2450", "typed")
    ev = events(buf)
    kinds = [e["type"] for e in ev]
    assert kinds[0] == "request" and ev[0]["source"] == "typed"
    assert {"type": "status", "state": "thinking", "detail": ""} in ev
    tools = [e for e in ev if e["type"] == "tool"]
    assert [t["phase"] for t in tools] == ["start", "end"] and tools[1]["ok"]
    assert "".join(e["text"] for e in ev if e["type"] == "delta") == "That's 441."
    assert ev[-1]["type"] == "answer" and ev[-1]["text"] == "That's 441."


def test_confirmation_round_trip_through_the_app():
    sent = []
    s, buf = make([call("send_text_message", to="+15551234567", text="late"), "Sent."],
                  mocks={"send_text_message": lambda to, text: sent.append(to) or "Sent."})

    def app_clicks_allow():
        for _ in range(200):
            ev = [e for e in events(buf) if e["type"] == "confirm"]
            if ev:
                s.handle({"type": "confirm_reply", "id": ev[0]["id"], "approve": True})
                return
            time.sleep(0.01)

    threading.Thread(target=app_clicks_allow, daemon=True).start()
    s.run_request("text +15551234567 I'm late", "typed")
    ev = events(buf)
    confirm = [e for e in ev if e["type"] == "confirm"][0]
    assert "+15551234567" in confirm["what"]
    assert {"type": "confirm_done", "id": confirm["id"], "approve": True} in ev
    assert sent == ["+15551234567"]


def test_deny_from_the_app_blocks_the_action():
    sent = []
    s, buf = make([call("send_text_message", to="+1555", text="x"), "Okay, not sending."],
                  mocks={"send_text_message": lambda to, text: sent.append(to) or "Sent."})
    threading.Timer(0.05, lambda: s.handle({"type": "confirm_reply",
                                            "id": [e for e in events(buf) if e["type"] == "confirm"][0]["id"],
                                            "approve": False})).start()
    s.run_request("text +1555 x", "typed")
    assert sent == []


def test_commands():
    s, buf = make([])
    s.handle({"type": "ask", "text": "  open notes "})
    assert s.requests.get_nowait() == ("open notes", "typed", [])
    s.handle({"type": "ask", "text": "   "})
    assert s.requests.empty()
    s.handle({"type": "listen"})
    assert s.listen_now.is_set()
    s.handle({"type": "set", "key": "hands_free", "value": False})
    assert s.hands_free is False and events(buf)[-1]["type"] == "settings"
    s.handle({"type": "undo"})
    assert s.requests.get_nowait() == ("__undo__", "button")


def test_music_remembers_an_explicit_correction_after_failed_lookup():
    from onyx.mac.osa import MacError

    queries = []

    def play(query):
        queries.append(query)
        if "Weakened" in query:
            raise MacError("No matching track")
        return "Playing Heartless by The Weeknd in Apple Music."

    s, _ = make([], mocks={"play_song": play})
    s.run_request("Play Heartless by the Weakened.", "ptt")
    s.run_request("I meant The Weeknd.", "ptt")
    s.run_request("Play Heartless by the Weakened.", "ptt")
    assert queries == ["Heartless by the Weakened", "Heartless by The Weeknd", "Heartless by The Weeknd"]


def test_requested_screen_read_starts_before_thinking():
    for request in ("What is happening on my screen?", "What's going on on my screen?"):
        s, buf = make(["Your editor is visible."], mocks={"look_at_screen": lambda scope: "Editor"})
        s.run_request(request, "ptt")
        ev = events(buf)
        stages = [e["state"] if e["type"] == "status" else e["phase"]
                  for e in ev if e["type"] in ("status", "tool")]
        assert stages == ["reading", "start", "end", "thinking"]
        assert any(e.get("name") == "look_at_screen" and e.get("args") == {"scope": "all"} for e in ev)


def test_simple_screen_question_speaks_observed_text_without_model(monkeypatch):
    from types import SimpleNamespace

    from onyx.tools import screen
    from onyx.vision.layout import Line, Window

    window = Window("Terminal", "Traceback", 0, 100, 500, 500)
    state = SimpleNamespace(front_app="Terminal", windows=[window], lines=[
        Line("Other app text", 550, 110, 100, 15, 1),
        Line("Traceback (most recent call last):", 30, 120, 100, 15, 1),
        Line("SONDecodeError: invalid input", 30, 140, 100, 15, 1),
    ])
    watcher = SimpleNamespace(state=state, private_apps={"Passwords"})
    monkeypatch.setattr(screen, "has_permission", lambda: True)
    monkeypatch.setattr(screen, "_live", lambda: watcher)
    monkeypatch.setattr(screen, "visible_windows", lambda: [window])
    monkeypatch.setattr(screen, "frontmost_app", lambda: "Terminal")
    monkeypatch.setattr(screen, "_visible_editor_text", lambda app: "JSONDecodeError: invalid input")
    s, buf = make([])
    s.run_request("What's on my screen?", "ptt")
    answer = next(e for e in events(buf) if e["type"] == "answer")
    assert answer["fast"] and answer["text"] == "Terminal is in front. I can read “JSONDecodeError: invalid input”"
    assert s.agent.history_tainted()
    assert any(m["role"] == "tool" and m["content"].startswith("<untrusted") for m in s.agent.history)
    assert "JSONDecodeError" not in s.agent.history[-1]["content"]
    monkeypatch.setattr(screen, "frontmost_app", lambda: "Passwords")
    assert screen.screen_overview() == "Passwords is in front. Its contents are private."


def test_quiet_command_retry_only_queues_known_commands(monkeypatch):
    from types import SimpleNamespace

    import numpy as np
    from onyx.voice.asr import strip_wake_word

    audio = np.ones(8000, dtype=np.float32) * 0.02
    monkeypatch.setattr("onyx.voice.asr.quiet_speech_retry", lambda samples: samples * 4)
    for second, expected in (("What's on my screen?", ("What's on my screen?", "ptt")),
                             ("Some background conversation", None)):
        s, _ = make([])
        guesses = iter(("", second))
        s.asr = SimpleNamespace(transcribe=lambda _samples: (next(guesses), 0))
        s._handle_utterance(audio, True, strip_wake_word, mode="command")
        assert (s.requests.get_nowait() if not s.requests.empty() else None) == expected


def test_background_without_detected_speech_does_not_queue_model_request(monkeypatch):
    from types import SimpleNamespace

    import numpy as np
    from onyx.voice.asr import strip_wake_word

    s, _ = make([])
    s.asr = SimpleNamespace(transcribe=lambda _samples: ("Who bless me?", 0))
    monkeypatch.setattr("onyx.voice.vad.SpeechDetector", lambda: SimpleNamespace(is_speech=lambda *_: False))
    s._handle_utterance(np.zeros(8000, dtype=np.float32), True, strip_wake_word, mode="command")
    assert s.requests.empty()


def test_idle_speech_models_are_unloaded_to_free_memory():
    import io

    from onyx.server import Server

    s = Server(io.StringIO())

    class Voice:
        speaking = False

    s.asr, s.speaker = object(), Voice()
    now = s.last_voice = s.last_spoke = 1000.0
    assert s._unload_idle(now + 30) == []                       # recently used: kept
    assert s._unload_idle(now + s.ASR_IDLE_S + 1) == ["speech recognition"]
    assert s.asr is None and s.speaker is not None
    s.speaker.speaking = True
    assert s._unload_idle(now + s.VOICE_IDLE_S + 1) == []       # never mid-sentence
    s.speaker.speaking = False
    assert s._unload_idle(now + s.VOICE_IDLE_S + 1) == ["voice"] and s.speaker is None


def test_composer_confirm_carries_fields_and_returns_edits():
    sent = []
    s, buf = make([call("send_text_message", to="+1555", text="Running late"), "Sent."],
                  mocks={"send_text_message": lambda to, text: sent.append((to, text)) or "Sent."})

    def app_edits_and_sends():
        for _ in range(500):
            ev = [e for e in events(buf) if e["type"] == "confirm"]
            if ev:
                assert ev[0]["composer"] == "whatsapp" and ev[0]["args"] == {"to": "+1555", "text": "Running late"}
                s.handle({"type": "confirm_reply", "id": ev[0]["id"], "approve": True,
                          "args": {"to": "+1555", "text": "Running 10 min late"}})
                return
            time.sleep(0.01)

    threading.Thread(target=app_edits_and_sends, daemon=True).start()
    s.run_request("text +1555 running late", "typed")
    assert sent == [("+1555", "Running 10 min late")]
