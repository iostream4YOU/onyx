"""Apple Notes: "open Notes and write …" creates a real note, reliably.

Writing through Notes' scripting interface doesn't depend on where the cursor
is, so dictated text always lands in a new note and never in the wrong window.
"""

from __future__ import annotations

import html

from onyx.mac.osa import applescript, q
from onyx.safety.journal import undo_handler
from onyx.tools.registry import Risk, ToolOutput, tool


def _note_html(text: str) -> str:
    lines = text.strip().splitlines() or [""]
    return "".join(f"<div>{html.escape(line) or '<br>'}</div>" for line in lines)


@tool(Risk.CHANGE)
def write_note(text: str, title: str = "") -> ToolOutput:
    """Create a new note in Apple Notes containing exactly the text the user dictated, and show it.
    Use this for "open Notes and type/write …" or "make a note that …".

    Args:
        text: The note's content, word for word as the user said it.
        title: Optional title. Leave empty to use the first line.
    """
    props = f"name:{q(title)}, body:{q(_note_html(text))}" if title.strip() else f"body:{q(_note_html(text))}"
    note_id = applescript(f"""
    tell application "Notes"
        activate
        set newNote to make new note with properties {{{props}}}
        show newNote
        return id of newNote
    end tell""", timeout=20)
    shown = title.strip() or text.strip().splitlines()[0][:60]
    return ToolOutput(f"Created a note: “{shown}”.", undo={"kind": "delete_note", "id": note_id}, summary=f"Note: {shown}")


@undo_handler("delete_note")
def _undo_note(r: dict) -> str:
    applescript(f'tell application "Notes" to delete note id {q(r["id"])}')
    return "Deleted that note (it's in Recently Deleted in Notes)."
