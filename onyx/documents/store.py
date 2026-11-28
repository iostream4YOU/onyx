"""Files attached to the current conversation, with retrieval over their contents.

Small files are given to the model whole. Big ones are split into page-tagged
chunks and the chunks most relevant to the question are retrieved with BM25, so
a 60-page PDF fits the 4B model's context and answers cite the right pages.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from onyx.documents.ingest import Document, describe_image, ingest

WHOLE_LIMIT = 5500  # characters: below this, send everything
CHUNK = 700
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are", "was", "what", "this", "that", "it",
         "my", "me", "i", "you", "does", "do", "how", "with", "from", "by", "at", "be", "about", "tell", "please", "can"}


@dataclass
class Chunk:
    doc: str
    page: int
    text: str


def _tokens(s: str) -> list[str]:
    return [w for w in _WORD.findall(s.lower()) if w not in _STOP and len(w) > 1]


def _chunks(doc: Document) -> list[Chunk]:
    out: list[Chunk] = []
    for i, page in enumerate(doc.pages):
        paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=\S)", page) if p.strip()]
        buf = ""
        for para in paras:
            if buf and len(buf) + len(para) > CHUNK:
                out.append(Chunk(doc.name, i + 1, buf))
                buf = ""
            buf = (buf + "\n" + para).strip()
        if buf:
            out.append(Chunk(doc.name, i + 1, buf))
    return out


def bm25(query: str, chunks: list[Chunk], k: int = 5) -> list[Chunk]:
    q = _tokens(query)
    if not q:
        return chunks[:k]
    docs = [Counter(_tokens(c.text)) for c in chunks]
    n = len(docs)
    avg = sum(sum(d.values()) for d in docs) / max(n, 1)
    df = Counter(t for d in docs for t in set(d))
    scores = []
    for i, d in enumerate(docs):
        length = sum(d.values()) or 1
        s = 0.0
        for t in q:
            if t not in d:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            s += idf * d[t] * 2.2 / (d[t] + 1.2 * (0.25 + 0.75 * length / avg))
        scores.append((s, i))
    best = [i for s, i in sorted(scores, reverse=True)[:k] if s > 0] or list(range(min(k, n)))
    return [chunks[i] for i in sorted(best)]  # keep reading order


class AttachmentStore:
    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}
        self.fresh: list[str] = []  # attached since the last request

    def add(self, path: str, progress=None) -> Document:
        doc = ingest(path, progress)
        name, n = doc.name, 2
        while name in self.docs and self.docs[name].path != doc.path:
            name = f"{doc.name} ({n})"
            n += 1
        doc.name = name
        self.docs[name] = doc
        self.fresh.append(name)
        return doc

    def remove(self, name: str) -> None:
        self.docs.pop(name, None)

    def clear(self) -> None:
        self.docs.clear()
        self.fresh.clear()

    def context_line(self) -> str:
        return " · ".join(d.summary() for d in self.docs.values())

    def _pick(self, name: str) -> list[Document]:
        if not name:
            return list(self.docs.values())
        low = name.lower()
        hits = [d for n, d in self.docs.items() if low in n.lower()]
        return hits or list(self.docs.values())

    def read(self, question: str = "", name: str = "", page: int = 0, limit: int = 6000) -> str:
        if not self.docs:
            return "No files are attached. Ask the user to attach one with the + button or by dragging it onto the notch."
        docs = self._pick(name)
        parts: list[str] = []
        if page:
            for d in docs:
                if 1 <= page <= len(d.pages):
                    parts.append(f"[{d.name} · page {page}]\n{d.pages[page - 1]}")
            return "\n\n".join(parts)[:limit] or f"There's no page {page}."
        total = sum(d.chars for d in docs)
        for d in docs:
            if d.kind == "image":
                parts.append(describe_image(d))
        texty = [d for d in docs if d.kind != "image"]
        if total <= WHOLE_LIMIT:
            for d in texty:
                for i, p in enumerate(d.pages):
                    tag = f"[{d.name} · page {i + 1}]" if d.kind == "pdf" else f"[{d.name}]"
                    parts.append(f"{tag}\n{p}")
        else:
            chunks = [c for d in texty for c in _chunks(d)]
            for c in bm25(question, chunks, k=6):
                parts.append(f"[{c.doc} · page {c.page}]\n{c.text}")
            parts.append(f"(Showing the parts most relevant to the question out of {total:,} characters. "
                         "Ask for a page number to read a specific page.)")
        return "\n\n".join(parts)[:limit]
