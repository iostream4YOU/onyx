"""Small persistent user settings in ~/.onyx/settings.json (e.g. the chosen voice)."""

from __future__ import annotations

import json
import os
from pathlib import Path


def _path() -> Path:
    return Path(os.environ.get("ONYX_HOME", Path.home() / ".onyx")) / "settings.json"


def load() -> dict:
    try:
        return json.loads(_path().read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def get(key: str, default=None):
    return load().get(key, default)


def save(key: str, value) -> None:
    data = load()
    data[key] = value
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2))
