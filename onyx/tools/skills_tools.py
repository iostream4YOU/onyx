"""Teach mode as tools: "Onyx, watch me…", "Onyx, done", and running learned skills by name."""

from __future__ import annotations

import json

from onyx.safety.journal import undo_handler
from onyx.teach import skills as S
from onyx.tools.registry import Risk, ToolOutput, tool

_session: dict = {"recorder": None, "name": "", "on_step": None}


def start_recording(name: str = "", on_step=None) -> str:
    from onyx.teach.recorder import Recorder

    if _session["recorder"] is not None and _session["recorder"].active:
        return "I'm already watching."
    rec = Recorder(on_step=on_step or _session.get("on_step"))
    rec.start()
    _session.update(recorder=rec, name=name)
    return "Watching. Do the task once, then say “Onyx, done”."


def stop_recording(name: str = "", description: str = "") -> S.Skill | None:
    rec = _session.get("recorder")
    if rec is None:
        return None
    raw = rec.stop()
    _session["recorder"] = None
    skill = S.compile_skill(raw, name or _session.get("name") or f"skill {len(S.all_skills()) + 1}", description)
    if not skill.steps:
        return skill
    S.save(skill)
    return skill


def is_recording() -> bool:
    rec = _session.get("recorder")
    return rec is not None and rec.active


@tool(Risk.CHANGE)
def start_teaching(task_name: str = "") -> str:
    """Start teach mode: watch the user do a task once so it can be repeated later by name.
    Use for "watch me", "let me show you how to…", "learn how I…".

    Args:
        task_name: Short name for the task, e.g. "export to PDF" or "post standup".
    """
    return start_recording(task_name)


@tool(Risk.CHANGE)
def stop_teaching(name: str = "", description: str = "") -> ToolOutput:
    """Stop teach mode and save what the user did as a skill.

    Args:
        name: Name for the skill, e.g. "export to PDF".
        description: One line saying what it does.
    """
    skill = stop_recording(name, description)
    if skill is None:
        return ToolOutput("I wasn't watching anything.")
    if not skill.steps:
        return ToolOutput("I didn't see any steps I could repeat, so I didn't save a skill.")
    params = f" It takes: {', '.join(skill.params)}." if skill.params else ""
    return ToolOutput(f"Learned “{skill.name}” with {len(skill.steps)} steps.{params}",
                      undo={"kind": "delete_skill", "name": skill.name}, summary=f"Learned skill {skill.name}")


@tool()
def list_skills() -> str:
    """List the skills the user has taught, with their steps."""
    items = S.all_skills()
    if not items:
        return "No skills yet. Say “Onyx, watch me” and do a task once."
    return "\n\n".join(f"{s.signature}: {s.description}\n{S.describe(s)}" for s in items)


def _skill_risk(args: dict) -> Risk:
    from onyx.teach.replay import risky

    skill = S.load(str(args.get("name", "")))
    return Risk.DANGER if skill is not None and risky(skill) else Risk.CHANGE


@tool(Risk.CHANGE, risk_fn=_skill_risk)
def run_skill(name: str, values: str = "") -> str:
    """Run a skill the user taught, filling in its parameters.

    Args:
        name: The skill's name, e.g. "export_to_pdf".
        values: JSON object with values for the skill's parameters, e.g. {"message": "Shipped the PDF reader"}.
    """
    from onyx.teach.replay import run

    skill = S.load(name)
    if skill is None:
        raise ValueError(f"I don't know a skill called {name}. Known: {', '.join(s.name for s in S.all_skills()) or 'none'}.")
    vals = json.loads(values) if values.strip().startswith("{") else ({next(iter(skill.params)): values} if values and skill.params else {})
    return run(skill, {k: str(v) for k, v in vals.items()})


@undo_handler("delete_skill")
def _undo_skill(r: dict) -> str:
    p = S.skills_dir() / f"{r['name']}.json"
    if p.exists():
        p.unlink()
        return f"Forgot the skill “{r['name']}”."
    return "That skill is already gone."
