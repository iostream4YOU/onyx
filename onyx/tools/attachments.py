"""Tools over the files attached to the conversation (the notch's + button, drag-and-drop, paste)."""

from __future__ import annotations

from onyx import runtime
from onyx.tools.registry import tool


@tool(untrusted=True, max_output=6200)
def read_attachment(question: str = "", name: str = "", page: int = 0) -> str:
    """Read the files the user attached (PDFs, scanned documents, images, Word files): returns the parts relevant
    to the question, everything for small files, or one page. For images it gives the text in the image, what the
    scene looks like, faces and QR codes.

    Args:
        question: What the user wants to know, used to find the right part of a long document.
        name: Optional file name if several are attached.
        page: Optional page number to read a specific page of a PDF.
    """
    return runtime.attachments().read(question=question, name=name, page=page)


@tool()
def list_attachments() -> str:
    """List the files attached to this conversation."""
    line = runtime.attachments().context_line()
    return line or "No files are attached."


@tool(untrusted=True)
def attach_file(path: str) -> str:
    """Attach a file from the Mac (e.g. "look at the invoice PDF in my Downloads") so you can read it and answer
    questions about it. Find the path with search_files first if needed.

    Args:
        path: Path to the file, e.g. "~/Downloads/invoice.pdf".
    """
    from onyx.tools.files import resolve

    doc = runtime.attachments().add(str(resolve(path)))
    return f"Attached {doc.summary()}. Use read_attachment to read it."
