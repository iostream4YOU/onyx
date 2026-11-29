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
