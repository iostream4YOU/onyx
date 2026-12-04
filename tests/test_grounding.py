import json

from onyx.agent.loop import Agent, grounding_problem
from onyx.llm.fake import ScriptedLLM
from onyx.tools import load_all


def call(_tool, **args):
    return f"<tool_call>{json.dumps({'name': _tool, 'arguments': args})}</tool_call>"


def test_detects_ungrounded_replies():
    assert grounding_problem("I can't see the error you're referring to.")
    assert grounding_problem("I don't have access to your messages.")
    assert grounding_problem("I'll send a text to Sam saying you're late.")
    assert grounding_problem('The text on your clipboard is: "hello"')
    # Grounded or harmless replies are left alone.
    for ok in ["18% of 2450 is 441.", "Who should I send it to?", "Hi! What can I do for you?",
               "Paris is the capital of France.", "I can't run that command because it deletes your home folder."]:
        assert grounding_problem(ok) is None, ok


def test_refusal_is_sent_back_and_corrected():
    events = []
    llm = ScriptedLLM(["I can't see the error you're referring to.", "It says pandas is missing."])
    r = Agent(llm, load_all(), mocks={"look_at_screen": lambda scope="all": "ModuleNotFoundError: pandas"}).run(
        "what does this error mean?", on_event=lambda k, d: events.append(k))
    assert r.regrounded and r.text == "It says pandas is missing."
    assert [c.name for c in r.calls] == ["look_at_screen"]
    assert "retract" in events


def test_only_once_and_not_after_tools():
    llm = ScriptedLLM(["I can't see it.", "I still can't see it."])
    r = Agent(llm, load_all()).run("what's that?")
    assert r.text == "I still can't see it." and r.steps == 2  # no infinite loop

    llm = ScriptedLLM([call("calculate", expression="2+2"), "I'll remember 4 is the answer."])
    r = Agent(llm, load_all()).run("2+2?")
    assert not r.regrounded  # a tool already ran this turn


def test_guessed_clipboard_is_replaced_by_a_real_read():
    llm = ScriptedLLM(['The text on your clipboard is: "Hello, this is a test."', "It says: ship v2 on Friday."])
    r = Agent(llm, load_all(), mocks={"get_clipboard": lambda: "ship v2 on Friday"}).run("what's on my clipboard?")
    assert [c.name for c in r.calls] == ["get_clipboard"] and "Friday" in r.text
    # The invented draft was dropped from the conversation.
    assert not any("Hello, this is a test" in m["content"] for m in llm.calls[1])


def test_broken_promise_gets_a_nudge_not_an_automatic_action():
    llm = ScriptedLLM(["I'll send a text to Sam now.", call("send_text_message", to="+1555", text="late"), "Cancelled."])
    r = Agent(llm, load_all(), confirm=lambda w, y: False, mocks={"send_text_message": lambda to, text: "sent"}).run("text sam I'm late")
    assert r.regrounded and r.calls[0].name == "send_text_message" and r.calls[0].decision == "declined"
    assert any(m["content"].startswith("[auto-check]") for m in llm.calls[1])


def test_promise_after_a_lookup_is_sent_back():
    llm = ScriptedLLM([call("get_clipboard"), "Your clipboard says Kokoro. I'll search for that on Google.",
                       call("search_web", query="Kokoro"), "Searching now."])
    r = Agent(llm, load_all(), mocks={"get_clipboard": lambda: "Kokoro", "search_web": lambda query, browser="": "ok"}).run(
        "search my clipboard text")
    assert [c.name for c in r.calls] == ["get_clipboard", "search_web"] and r.regrounded


def test_no_nudge_after_a_real_action():
    llm = ScriptedLLM([call("create_reminder", title="Call mom", due="tomorrow 5pm"), "I'll remind you tomorrow at 5 PM."])
    r = Agent(llm, load_all(), mocks={"create_reminder": lambda title, due="": "ok"}).run("remind me to call mom")
    assert not r.regrounded and r.steps == 2


def test_selection_is_read_before_the_model_starts():
    llm = ScriptedLLM([call("search_web", query="Kokoro TTS"), "Searching."])
    r = Agent(llm, load_all(), mocks={"get_selected_text": lambda: "Kokoro TTS", "search_web": lambda query, browser="": "ok"}).run(
        "search what I selected on google")
    assert [c.name for c in r.calls] == ["get_selected_text", "search_web"]
    assert any("Kokoro TTS" in m["content"] for m in llm.calls[0] if m["role"] == "tool")


def test_current_screen_question_reads_front_window_before_answer():
    llm = ScriptedLLM(["The exception is a ValueError."])
    r = Agent(llm, load_all(), mocks={"look_at_screen": lambda scope: "ValueError: invalid input"}).run(
        "What exception is on screen and what caused it.")
    assert [(c.name, c.args, c.ok) for c in r.calls] == [("look_at_screen", {"scope": "front window"}, True)]
    assert any("ValueError: invalid input" in m["content"] for m in llm.calls[0] if m["role"] == "tool")


def test_screen_history_and_general_questions_do_not_prefetch_current_screen():
    for request in ("What was on my screen earlier?", "What is screen resolution?", "Don't look at my screen.",
                    "What was happening on my screen?", "Remind me to look at my screen later"):
        result = Agent(ScriptedLLM(["Answer."]), load_all(), mocks={"look_at_screen": lambda scope: "live"}).run(request)
        assert not result.calls
