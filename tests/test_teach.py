import json

import pytest

from onyx.mac.osa import MacError
from onyx.safety.policy import Decision, Policy
from onyx.teach import replay, skills as S
from onyx.tools import load_all

RECORDING = [
    {"action": "open_app", "app": "Slack"},
    {"action": "click", "app": "Slack", "role": "AXStaticText", "label": "#standup"},
    {"action": "click", "app": "Slack", "role": "AXTextArea", "label": "Message #standup"},
    {"action": "type", "app": "Slack", "text": "Yesterday: shipped the "},
    {"action": "type", "app": "Slack", "text": "PDF reader"},
    {"action": "click", "app": "Slack", "role": "AXButton", "label": ""},  # unlabelled: dropped
    {"action": "keys", "app": "Slack", "keys": "return"},
    {"action": "open_app", "app": "Finder"},  # trailing switch away: dropped
]


def test_recording_compiles_into_a_parameterised_skill(sandbox):
    skill = S.compile_skill(RECORDING, "Post standup", "Post my standup update in Slack")
    assert skill.name == "post_standup"
    assert skill.params == {"message_standup": "Yesterday: shipped the PDF reader"}  # merged typing, named after the field
    assert [s["action"] for s in skill.steps] == ["open_app", "click", "click", "type", "keys"]
    assert skill.signature == "post_standup(message_standup)"
    S.save(skill)
    assert S.load("post standup").params == skill.params
    assert "post_standup(message_standup)" in S.skills_line()


def test_passwords_are_never_recorded(sandbox):
    skill = S.compile_skill([{"action": "open_app", "app": "Bank"}, {"action": "secret", "app": "Bank"}], "login")
    assert skill.steps[-1] == {"action": "pause", "reason": "a password was typed here (never recorded)"}
    assert not skill.params


def test_risky_skills_need_approval(sandbox):
    S.save(S.compile_skill(RECORDING, "post standup"))  # ends by pressing Return
    S.save(S.compile_skill([{"action": "open_app", "app": "Notes"},
                            {"action": "click", "app": "Notes", "role": "AXButton", "label": "New Note"}], "new note"))
    tools, pol = load_all(), Policy()
    t = tools.get("run_skill")
    assert pol.evaluate(t, {"name": "post_standup"}, tainted=False).decision == Decision.CONFIRM
    assert pol.evaluate(t, {"name": "new_note"}, tainted=False).decision == Decision.ALLOW


def test_replay_stops_cleanly_when_a_control_is_missing(sandbox, monkeypatch):
    skill = S.compile_skill(RECORDING, "post standup")
    did = []
    monkeypatch.setattr(replay, "_wait_front", lambda app, t: True)
    monkeypatch.setattr(replay.subprocess, "run", lambda *a, **k: did.append("open"))
    monkeypatch.setattr(replay, "_find", lambda app, role, label, timeout=4.0: None if label.startswith("Message") else object())
    monkeypatch.setattr(replay, "_AS", lambda: type("AS", (), {"AXUIElementPerformAction": staticmethod(lambda el, a: 0)}))
    monkeypatch.setattr(replay.time, "sleep", lambda s: None)
    monkeypatch.setattr("onyx.tools.apps.resolve_app", lambda n: (n, f"/Applications/{n}.app"))
    with pytest.raises(MacError, match="couldn't find “Message #standup” in Slack"):
        replay.run(skill, {"message_standup": "Shipped teach mode"})


def test_replay_fills_parameters(sandbox, monkeypatch):
    skill = S.compile_skill(RECORDING[:5], "post standup")
    typed = []
    monkeypatch.setattr(replay, "_wait_front", lambda app, t: True)
    monkeypatch.setattr(replay.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(replay, "_find", lambda *a, **k: object())
    monkeypatch.setattr(replay, "_AS", lambda: type("AS", (), {"AXUIElementPerformAction": staticmethod(lambda el, a: 0)}))
    monkeypatch.setattr(replay, "_type_unicode", typed.append)
    monkeypatch.setattr(replay.time, "sleep", lambda s: None)
    monkeypatch.setattr(replay, "frontmost_app", lambda: "Slack")
    monkeypatch.setattr("onyx.tools.apps.resolve_app", lambda n: (n, f"/Applications/{n}.app"))
    out = replay.run(skill, {"message_standup": "Shipped teach mode"})
    assert typed == ["Shipped teach mode"] and "4 steps" in out


def test_run_skill_tool_accepts_json_or_plain_value(sandbox, monkeypatch):
    from onyx.tools import skills_tools

    S.save(S.compile_skill(RECORDING[:5], "post standup"))
    got = {}
    monkeypatch.setattr("onyx.teach.replay.run", lambda skill, values: got.update(values) or "ok")
    skills_tools.run_skill("post_standup", json.dumps({"message_standup": "A"}))
    assert got == {"message_standup": "A"}
    skills_tools.run_skill("post_standup", "Plain text update")
    assert got == {"message_standup": "Plain text update"}
