"""Append-only action journal with undo.

Every action that changes something is written here, along with a serializable
recipe for reversing it. `undo_last()` works across restarts because the recipe
is data (for example {"kind": "move", "src": ..., "dst": ...}), not a closure.
Declined and blocked actions are logged too, so the file doubles as an audit log.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

UNDO_HANDLERS: dict[str, Callable[[dict], str]] = {}


def undo_handler(kind: str):
    def deco(fn: Callable[[dict], str]):
        UNDO_HANDLERS[kind] = fn
        return fn

    return deco


class Journal:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _append(self, rec: dict) -> None:
        with self._lock, self.path.open("a") as f:
            f.write(json.dumps(rec, default=str) + "\n")

    def record(
        self,
        tool: str,
        args: dict,
        *,
        status: str,
        summary: str = "",
        undo: dict | None = None,
        reason: str = "",
    ) -> str:
        rid = uuid.uuid4().hex[:10]
        self._append(
            {
                "type": "action",
                "id": rid,
                "ts": time.time(),
                "tool": tool,
                "args": args,
                "status": status,  # done | declined | blocked | failed
                "summary": summary,
                "undo": undo,
                "reason": reason,
            }
        )
        return rid

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        actions: list[dict] = []
        undone: set[str] = set()
        for line in self.path.read_text().splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("type") == "action":
                actions.append(rec)
            elif rec.get("type") == "undone":
                undone.add(rec["id"])
        for a in actions:
            a["undone"] = a["id"] in undone
        return actions

    def last_undoable(self) -> dict | None:
        for a in reversed(self.entries()):
            if a["status"] == "done" and a.get("undo") and not a["undone"]:
                return a
        return None

    def undo_last(self) -> str:
        entry = self.last_undoable()
        if entry is None:
            return "There's nothing to undo."
        recipe = entry["undo"]
        handler = UNDO_HANDLERS.get(recipe.get("kind", ""))
        if handler is None:
            return f"I don't know how to undo '{entry['summary'] or entry['tool']}'."
        msg = handler(recipe)
        self._append({"type": "undone", "id": entry["id"], "ts": time.time()})
        return msg
