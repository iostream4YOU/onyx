"""Shared services that tools need (memory, journal). Set up once by the app."""

from __future__ import annotations

from onyx.config import get_config
from onyx.memory.store import MemoryStore
from onyx.safety.journal import Journal

_memory: MemoryStore | None = None
_journal: Journal | None = None
_attachments = None


def memory() -> MemoryStore:
    global _memory
    if _memory is None:
        _memory = MemoryStore(get_config().memory_db)
    return _memory


def journal() -> Journal:
    global _journal
    if _journal is None:
        _journal = Journal(get_config().journal_path)
    return _journal


def override(memory_store: MemoryStore | None = None, journal_obj: Journal | None = None) -> None:
    global _memory, _journal
    if memory_store is not None:
        _memory = memory_store
    if journal_obj is not None:
        _journal = journal_obj


def attachments():
    """Files attached to the current conversation."""
    global _attachments
    if _attachments is None:
        from onyx.documents.store import AttachmentStore

        _attachments = AttachmentStore()
    return _attachments


def reset() -> None:
    """Forget overridden services (used after sandboxed benchmark runs)."""
    global _memory, _journal, _attachments
    _memory = _journal = _attachments = None
