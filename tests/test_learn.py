import json

from onyx.agent.loop import CallRecord, TurnResult
from onyx.learn import pipeline as P
from onyx.learn.tasks import HARD, practice_tasks
from onyx.bench.tasks import TASKS

SYS = {"role": "system", "content": "sys"}


def traj(final="Done, Spotify is open."):
    return [SYS, {"role": "user", "content": "[context] ...\n[request] open spotify"},
            {"role": "assistant", "content": '<tool_call>\n{"name": "open_app", "arguments": {"name": "Spotify"}}\n</tool_call>'},
            {"role": "tool", "content": "Spotify is open."}, {"role": "assistant", "content": final}]


def test_one_example_per_reply():
    ex = P.to_examples(traj(), tools=[{"t": 1}])
    assert len(ex) == 2 and ex[0]["messages"][-1]["content"].startswith("<tool_call>")
    assert ex[1]["messages"][-1]["content"] == "Done, Spotify is open." and ex[1]["tools"] == [{"t": 1}]


def test_corrected_attempts_are_dropped_and_long_replies_trimmed():
    bad = traj()[:2] + [{"role": "user", "content": "[auto-check] You said you can't..."}] + traj()[2:]
    assert P._clean_trajectory(bad) is None
    long = "Spotify is open now. " + "It is a music app. " * 15 + "Enjoy."
    cleaned = P._clean_trajectory(traj(long))
    assert cleaned[-1]["content"] == "Spotify is open now. It is a music app."


def test_eval_gate_never_trades_accuracy_for_speed():
    old = P.Score(57, 57, 15, 20, 2.1, 120, 3, 3000)
    worse = P.Score(56, 57, 18, 20, 1.5, 60, 0, 2000)
    assert P.better(worse, old) == (False, "it got a task wrong that the current model gets right")
    same = P.Score(57, 57, 15, 20, 2.1, 119, 3, 3000)
    assert P.better(same, old)[0] is False
    better = P.Score(57, 57, 17, 20, 2.0, 100, 1, 2900)
    ok, why = P.better(better, old)
    assert ok and "+2 tasks" in why and "fewer tokens" in why


def test_practice_tasks_never_overlap_the_held_out_sets():
    practice = {p for t in practice_tasks(300) for p in t.prompts}
    held_out = {p for t in TASKS + HARD for p in t.prompts}
    assert not practice & held_out
    assert len(HARD) == 20 and len({t.id for t in HARD}) == 20


def test_real_turns_are_recorded_only_when_clean(sandbox):
    ok = TurnResult(text="Spotify is open.", calls=[CallRecord("open_app", {}, "allow", True, "", 1.0, 1)])
    P.record_real_turn(traj(), ok)
    P.record_real_turn(traj(), TurnResult(text="", cancelled=True))
    P.record_real_turn(traj(), TurnResult(text="x", calls=[CallRecord("open_app", {}, "allow", False, "err", 1.0, 1)]))
    lines = (P.learn_dir() / "real.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["messages"][-1]["content"] == "Done, Spotify is open."
