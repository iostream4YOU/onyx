"""File tools, fenced to the user's home folder.

Writes never touch ~/Library or dot-folders. Reads refuse secrets (SSH keys,
cloud credentials, keychains, .env files), so even a successful prompt
injection can't make Onyx read and leak them. Overwrites are backed up first,
and "delete" means Trash, so every file action can be undone.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from onyx.config import get_config
from onyx.safety.journal import undo_handler
from onyx.tools.registry import Risk, ToolOutput, tool

SECRET_DIRS = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".onyx", "Keychains", ".password-store"}
SECRET_NAMES = {".env", ".netrc", ".npmrc", ".pypirc", "id_rsa", "id_ed25519", "credentials", "credentials.json"}
SECRET_SUFFIXES = {".pem", ".key", ".p12", ".keychain", ".keychain-db", ".kdbx"}
NAMED = {"desktop": "Desktop", "downloads": "Downloads", "documents": "Documents", "home": ".", "pictures": "Pictures", "music": "Music", "movies": "Movies"}
TEXT_LIKE = {".docx", ".doc", ".rtf", ".rtfd", ".odt", ".html", ".htm", ".webarchive"}


def _root() -> Path:
    return get_config().files_root.expanduser().resolve()


def resolve(path: str, *, write: bool = False) -> Path:
    root = _root()
    raw = path.strip().strip('"').strip("'")
    # "~" always means the files root (the home folder, or the benchmark sandbox).
    if raw == "~":
        raw = ""
    elif raw.startswith("~/"):
        raw = raw[2:]
    # Models don't know the real username and often invent one ("/Users/you/Desktop").
    # Any /Users/<name>/... path that isn't under the files root means "the home folder".
    m = re.match(r"^/Users/[^/]+/?(.*)$", raw)
    if m and not (Path(raw).resolve() == root or root in Path(raw).resolve().parents):
        raw = m.group(1)
    head, sep, tail = raw.partition("/")
    if not raw.startswith("/") and head.lower() in NAMED:
        raw = NAMED[head.lower()] + (sep + tail if sep else "")
    p = (Path(raw) if raw.startswith("/") else root / raw).resolve()
    if p != root and root not in p.parents:
        raise PermissionError("I can only work with files in the home folder. Use paths like ~/Desktop/notes.txt.")
    rel = p.relative_to(root).parts
    if any(part in SECRET_DIRS for part in rel) or p.name in SECRET_NAMES or p.suffix in SECRET_SUFFIXES:
        raise PermissionError("That looks like a secret or credential file, so I won't touch it.")
    if write and rel and (rel[0] == "Library" or rel[0].startswith(".")):
        raise PermissionError("I don't change files in Library or hidden folders.")
    return p


def _show(p: Path) -> str:
    try:
        return "~/" + str(p.relative_to(Path.home()))
    except ValueError:
        return str(p)


def _age(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%d %b %Y %H:%M")


@tool()
def search_files(query: str, limit: int = 10) -> str:
    """Find files and folders by name (and by content via Spotlight), newest first.

    Args:
        query: Words from the file name or contents, e.g. "tax return 2025".
        limit: Maximum results.
    """
    root = _root()
    found: dict[str, float] = {}
    use_spotlight = root == Path.home().resolve()
    if use_spotlight:
        for args in (["-name", query], [query]):
            try:
                out = subprocess.run(["mdfind", "-onlyin", str(root), *args], capture_output=True, text=True, timeout=8).stdout
            except subprocess.TimeoutExpired:
                continue
            for line in out.splitlines():
                if "/Library/" in line or "/." in line:
                    continue
                try:
                    found.setdefault(line, os.path.getmtime(line))
                except OSError:
                    pass
            if len(found) >= limit:
                break
    if not found:  # walk fallback (sandboxes, unindexed folders)
        words = query.lower().split()
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "Library"]
            for name in dirnames + filenames:
                if all(w in name.lower() for w in words):
                    full = os.path.join(dirpath, name)
                    found[full] = os.path.getmtime(full)
            if len(found) > 200:
                break
    if not found:
        return f"No files matching '{query}'."
    best = sorted(found.items(), key=lambda kv: -kv[1])[:limit]
    return "\n".join(f"{_show(Path(p))}  (modified {_age(t)})" for p, t in best)


@tool()
def list_folder(path: str = "~") -> str:
    """List what's inside a folder, newest first.

    Args:
        path: Folder path, or a name like "Downloads" or "Desktop".
    """
    p = resolve(path)
    if not p.is_dir():
        raise NotADirectoryError(f"{_show(p)} isn't a folder.")
    items = [c for c in p.iterdir() if not c.name.startswith(".")]
    items.sort(key=lambda c: -c.stat().st_mtime)
    lines = [f"{c.name}{'/' if c.is_dir() else ''}  ({_age(c.stat().st_mtime)})" for c in items[:40]]
    more = f"\n... and {len(items) - 40} more" if len(items) > 40 else ""
    return f"{_show(p)} has {len(items)} items:\n" + "\n".join(lines) + more if items else f"{_show(p)} is empty."


def _pdf_text(p: Path) -> str:
    from Quartz import PDFDocument
    from Foundation import NSURL

    doc = PDFDocument.alloc().initWithURL_(NSURL.fileURLWithPath_(str(p)))
    if doc is None:
        raise ValueError("couldn't open that PDF")
    return str(doc.string() or "")


@tool(untrusted=True)
def read_file(path: str, max_chars: int = 6000) -> str:
    """Read a text document: plain text, code, Markdown, PDF, Word, RTF or HTML.

    Args:
        path: File path, e.g. "~/Documents/notes.txt".
        max_chars: How much to read.
    """
    p = resolve(path)
    if not p.is_file():
        raise FileNotFoundError(f"There's no file at {_show(p)}.")
    if p.suffix.lower() == ".pdf":
        text = _pdf_text(p)
    elif p.suffix.lower() in TEXT_LIKE:
        text = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(p)], capture_output=True, text=True, timeout=20).stdout
    else:
        data = p.read_bytes()[: max_chars * 4]
        if b"\x00" in data[:2048]:
            raise ValueError("That's a binary file, not text.")
        text = data.decode("utf-8", errors="replace")
    return text[:max_chars] + ("\n[...]" if len(text) > max_chars else "")


@tool(Risk.CHANGE)
def write_file(path: str, content: str, overwrite: bool = False) -> ToolOutput:
    """Create a text file at exactly the given path, or replace one if overwrite is true. Missing parent
    folders are created automatically, so don't create a folder first. Replaced files are backed up.

    Args:
        path: Where to save, e.g. "~/Desktop/todo.txt".
        content: The full text to write.
        overwrite: Must be true to replace an existing file.
    """
    p = resolve(path, write=True)
    if p.exists() and not overwrite:
        raise FileExistsError(f"{_show(p)} already exists. Ask the user before overwriting it.")
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        backup = get_config().backups_dir / f"{int(time.time() * 1000)}-{p.name}"
        shutil.copy2(p, backup)
        undo = {"kind": "restore_backup", "path": str(p), "backup": str(backup)}
    else:
        undo = {"kind": "trash_created", "path": str(p)}
    p.write_text(content)
    return ToolOutput(f"Saved {len(content)} characters to {_show(p)}.", undo=undo, summary=f"Wrote {_show(p)}")


@tool(Risk.CHANGE)
def move_file(source: str, destination: str) -> ToolOutput:
    """Move or rename a file or folder. If destination is a folder, the item goes inside it.

    Args:
        source: Current path.
        destination: New path or target folder.
    """
    src = resolve(source, write=True)
    dst = resolve(destination, write=True)
    if not src.exists():
        raise FileNotFoundError(f"There's nothing at {_show(src)}.")
    if dst.is_dir():
        dst = dst / src.name
    if dst.exists():
        raise FileExistsError(f"{_show(dst)} already exists.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return ToolOutput(f"Moved {_show(src)} to {_show(dst)}.", undo={"kind": "move", "src": str(dst), "dst": str(src)}, summary=f"Moved {src.name}")


@tool(Risk.CHANGE)
def create_folder(path: str) -> ToolOutput:
    """Create a folder (and any missing parent folders).

    Args:
        path: Folder to create, e.g. "~/Documents/Projects".
    """
    p = resolve(path, write=True)
    if p.exists():
        return ToolOutput(f"{_show(p)} already exists.")
    p.mkdir(parents=True)
    return ToolOutput(f"Created {_show(p)}.", undo={"kind": "remove_empty_dir", "path": str(p)}, summary=f"Created {_show(p)}")


def _trash(p: Path) -> Path:
    root = _root()
    if root != Path.home().resolve():  # sandboxed (benchmarks): keep a private Trash
        bin_ = root / ".Trash"
        bin_.mkdir(exist_ok=True)
        dest = bin_ / f"{int(time.time() * 1000)}-{p.name}"
        shutil.move(str(p), str(dest))
        return dest
    from Foundation import NSURL, NSFileManager

    ok, url, err = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
        NSURL.fileURLWithPath_(str(p)), None, None
    )
    if not ok:
        raise OSError(str(err.localizedDescription()) if err else "couldn't move to Trash")
    return Path(str(url.path()))


@tool(Risk.CHANGE)
def move_to_trash(path: str) -> ToolOutput:
    """Move a file or folder to the Trash (recoverable; nothing is permanently deleted).

    Args:
        path: What to trash.
    """
    p = resolve(path, write=True)
    if not p.exists():
        raise FileNotFoundError(f"There's nothing at {_show(p)}.")
    where = _trash(p)
    return ToolOutput(f"Moved {_show(p)} to the Trash.", undo={"kind": "move", "src": str(where), "dst": str(p)}, summary=f"Trashed {p.name}")


@tool(Risk.CHANGE)
def open_file(path: str, reveal: bool = False) -> str:
    """Open a file or folder with its default app, or reveal it in Finder.

    Args:
        path: File or folder to open.
        reveal: true to show it selected in Finder instead of opening it.
    """
    p = resolve(path)
    if not p.exists():
        raise FileNotFoundError(f"There's nothing at {_show(p)}.")
    subprocess.run(["open", "-R", str(p)] if reveal else ["open", str(p)], check=True, capture_output=True, timeout=15)
    return f"{'Revealed' if reveal else 'Opened'} {_show(p)}."


# ---------------------------------------------------------------- undo recipes


@undo_handler("move")
def _undo_move(r: dict) -> str:
    src, dst = Path(r["src"]), Path(r["dst"])
    if not src.exists():
        return f"Can't undo: {src.name} is no longer where I left it."
    if dst.exists():
        return f"Can't undo: something already exists at {_show(dst)}."
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return f"Put {dst.name} back at {_show(dst)}."


@undo_handler("trash_created")
def _undo_created(r: dict) -> str:
    p = Path(r["path"])
    if p.exists():
        _trash(p)
        return f"Moved {p.name} to the Trash."
    return f"{p.name} is already gone."


@undo_handler("restore_backup")
def _undo_overwrite(r: dict) -> str:
    shutil.copy2(r["backup"], r["path"])
    return f"Restored the previous version of {Path(r['path']).name}."


@undo_handler("remove_empty_dir")
def _undo_mkdir(r: dict) -> str:
    p = Path(r["path"])
    try:
        p.rmdir()
        return f"Removed the folder {p.name}."
    except OSError:
        return f"{p.name} isn't empty any more, so I left it."
