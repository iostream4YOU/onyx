"""Skills: recorded tasks turned into reusable, parameterised step lists.

A recording is a list of raw steps (open an app, click a labelled control, type
text, press a shortcut). `compile_skill` merges and cleans them, and turns each
piece of typed text into a named parameter (named after the field it was typed
into), so "send the standup message" can be replayed later with new text.
Skills are plain JSON in ~/.onyx/skills/, easy to read, edit or delete.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from onyx.config import get_config

TEXT_ROLES = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"}


@dataclass
class Skill:
    name: str
    description: str
    steps: list[dict]
    params: dict[str, str] = field(default_factory=dict)  # parameter -> example value from the recording

    @property
    def signature(self) -> str:
        return f"{self.name}({', '.join(self.params)})" if self.params else self.name


def skills_dir() -> Path:
    d = get_config().data_dir / "skills"
    d.mkdir(parents=True, exist_ok=True)
    return d


def slug(text: str, fallback: str = "skill") -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s[:40] or fallback


def compile_skill(raw: list[dict], name: str, description: str = "") -> Skill:
    """Clean a recording into a skill with parameters."""
    steps: list[dict] = []
    params: dict[str, str] = {}
    last_field = ""
    for st in raw:
        act = st.get("action")
        if act == "open_app":
            if steps and steps[-1].get("action") == "open_app" and steps[-1]["app"] == st["app"]:
                continue
            steps.append({"action": "open_app", "app": st["app"]})
        elif act == "click":
            if st.get("role") in TEXT_ROLES:
                last_field = st.get("label", "")
            if not st.get("label"):
                continue  # unlabelled clicks can't be found again reliably; typing still lands in focus
            steps.append({k: st[k] for k in ("action", "app", "role", "label") if k in st})
        elif act == "type":
            text = st.get("text", "")
            if not text:
                continue
            if steps and steps[-1].get("action") == "type" and "param" in steps[-1]:
                params[steps[-1]["param"]] += text  # merge consecutive typing
                continue
            base = slug(last_field, "") or "text"
            pname, n = base, 2
            while pname in params:
                pname, n = f"{base}{n}", n + 1
            params[pname] = text
            steps.append({"action": "type", "param": pname})
        elif act == "keys":
            steps.append({"action": "keys", "keys": st["keys"]})
        elif act == "secret":
            steps.append({"action": "pause", "reason": "a password was typed here (never recorded)"})
    while steps and steps[-1].get("action") == "open_app":  # trailing app switch back to ONYX etc.
        steps.pop()
    return Skill(slug(name), description or name, steps, params)


def save(skill: Skill) -> Path:
    path = skills_dir() / f"{skill.name}.json"
    path.write_text(json.dumps(asdict(skill), indent=2))
    return path


def load(name: str) -> Skill | None:
    path = skills_dir() / f"{slug(name)}.json"
    if not path.exists():
        hits = [p for p in skills_dir().glob("*.json") if slug(name) in p.stem]
        if not hits:
            return None
        path = hits[0]
    data = json.loads(path.read_text())
    return Skill(**data)


def all_skills() -> list[Skill]:
    out = []
    for p in sorted(skills_dir().glob("*.json")):
        try:
            out.append(Skill(**json.loads(p.read_text())))
        except (json.JSONDecodeError, TypeError):
            continue
    return out


def skills_line() -> str:
    return ", ".join(f"{s.signature} – {s.description}" for s in all_skills()[:12])


def describe(skill: Skill) -> str:
    lines = []
    for i, st in enumerate(skill.steps, 1):
        a = st["action"]
        if a == "open_app":
            lines.append(f"{i}. open {st['app']}")
        elif a == "click":
            lines.append(f"{i}. click “{st['label']}” in {st['app']}")
        elif a == "type":
            lines.append(f"{i}. type {{{st['param']}}}")
        elif a == "keys":
            lines.append(f"{i}. press {st['keys']}")
        elif a == "pause":
            lines.append(f"{i}. pause: {st['reason']}")
    return "\n".join(lines)
