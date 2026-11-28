"""Long-term memory tools."""

from __future__ import annotations

from onyx import runtime
from onyx.safety.journal import undo_handler
from onyx.tools.registry import Risk, ToolOutput, tool


@tool(Risk.CHANGE)
def remember(fact: str) -> ToolOutput:
    """Save a fact about the user so you know it in future conversations (people, preferences, places).
    Call this whenever the user says "remember ...". Facts you only mention in conversation are forgotten.

    Args:
        fact: A self-contained sentence, e.g. "The user's sister is called Priya."
    """
    fid = runtime.memory().add(fact)
    return ToolOutput("Got it, I'll remember that.", undo={"kind": "forget_memory", "id": fid}, summary=f"Remembered: {fact[:60]}")


@tool()
def recall(query: str) -> str:
    """Search what you've been told to remember.

    Args:
        query: What to look up, e.g. "sister" or "favourite coffee".
    """
    hits = runtime.memory().search(query, k=5)
    return "\n".join(t for _, t in hits) if hits else "I don't have anything saved about that."


@tool(Risk.CHANGE)
def forget(query: str) -> ToolOutput:
    """Forget the saved fact that best matches the query.

    Args:
        query: Words from the fact to forget.
    """
    hits = runtime.memory().search(query, k=1)
    if not hits:
        return ToolOutput("I don't have anything saved about that.")
    fid, text = hits[0]
    runtime.memory().set_deleted(fid, True)
    return ToolOutput(f"Forgot: {text}", undo={"kind": "restore_memory", "id": fid}, summary=f"Forgot: {text[:60]}")


@undo_handler("forget_memory")
def _undo_remember(r: dict) -> str:
    runtime.memory().set_deleted(int(r["id"]), True)
    return "Okay, I've forgotten it again."


@undo_handler("restore_memory")
def _undo_forget(r: dict) -> str:
    runtime.memory().set_deleted(int(r["id"]), False)
    return f"Restored the memory: {runtime.memory().get(int(r['id']))}"
