"""Long-term memory: facts the user asked Onyx to remember, in local SQLite.

Search is SQLite FTS5 with BM25 ranking. The few most relevant facts are put into
each request's context automatically. Memory is only written by an explicit
`remember` call, and `remember` is a CHANGE action, so text from an untrusted
source can't quietly plant a memory: the user would be asked first.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path

_STOP = {
    "a", "an", "the", "is", "are", "was", "to", "of", "and", "or", "in", "on", "at", "for", "my", "me",
    "i", "you", "it", "what", "whats", "who", "how", "do", "does", "can", "please", "this", "that", "with",
    "be", "am", "your", "about", "tell", "set", "open", "turn", "make", "remind", "onyx",
}


class MemoryStore:
    def __init__(self, path: Path | str) -> None:
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS facts(
                    id INTEGER PRIMARY KEY, text TEXT NOT NULL, created REAL NOT NULL, deleted INTEGER DEFAULT 0);
                CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(text);
                """
            )
            self.db.commit()

    def add(self, text: str) -> int:
        text = " ".join(text.split())
        with self._lock:
            cur = self.db.execute("INSERT INTO facts(text, created) VALUES (?, ?)", (text, time.time()))
            fid = cur.lastrowid
            self.db.execute("INSERT INTO facts_fts(rowid, text) VALUES (?, ?)", (fid, text))
            self.db.commit()
        return int(fid)

    def set_deleted(self, fid: int, deleted: bool) -> None:
        with self._lock:
            self.db.execute("UPDATE facts SET deleted=? WHERE id=?", (int(deleted), fid))
            self.db.commit()

    def get(self, fid: int) -> str | None:
        row = self.db.execute("SELECT text FROM facts WHERE id=?", (fid,)).fetchone()
        return row[0] if row else None

    def all(self) -> list[tuple[int, str]]:
        return list(self.db.execute("SELECT id, text FROM facts WHERE deleted=0 ORDER BY id"))

    def search(self, query: str, k: int = 5) -> list[tuple[int, str]]:
        words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in _STOP and len(w) > 1]
        if not words:
            return []
        match = " OR ".join('"' + w.replace('"', "") + '"' for w in words)
        with self._lock:
            rows = self.db.execute(
                """SELECT f.id, f.text FROM facts_fts JOIN facts f ON f.id = facts_fts.rowid
                   WHERE facts_fts MATCH ? AND f.deleted = 0 ORDER BY bm25(facts_fts) LIMIT ?""",
                (match, k),
            ).fetchall()
        return [(int(a), b) for a, b in rows]

    def relevant(self, request: str, k: int = 3) -> list[str]:
        return [t for _, t in self.search(request, k)]
