"""Dictation: hold a key, talk, and clean text appears in whatever app you're in.

Cleanup runs on this Mac in a few microseconds, without the language model:
  - filler words go ("um", "uh", "you know,")
  - spoken corrections are applied: "meet at 5, actually make that 6" -> "meet at 6",
    "send it to Sam, no wait, to Priya" -> "send it to Priya", "... scratch that" drops the sentence
  - spoken punctuation and layout: "comma", "question mark", "new line", "new paragraph",
    "bullet point milk" -> "• milk" on its own line
"""

from __future__ import annotations

import re

_FILLERS = re.compile(r"(?<![\w'])(?:u+m+|u+h+m*|e+r+m*|a+h+|hmm+|mm+|you know,|i mean,)(?![\w'])[,.]?\s*", re.I)
_PUNCT = [
    (r"\s*\b(?:comma)\b", ","), (r"\s*\b(?:period|full stop)\b", "."), (r"\s*\bquestion mark\b", "?"),
    (r"\s*\bexclamation (?:mark|point)\b", "!"), (r"\s*\b(?:colon)\b", ":"), (r"\s*\bsemicolon\b", ";"),
    (r"\s*\b(?:dash)\b", " -"), (r"\s*\bnew paragraph\b[,.]?\s*", "\n\n"), (r"\s*\b(?:new line|next line)\b[,.]?\s*", "\n"),
    (r"\s*\bopen (?:quote|quotes)\b\s*", ' "'), (r"\s*\b(?:close|end) (?:quote|quotes)\b", '"'),
    (r"\s*\bsmiley face\b", " :)"),
]
_SCRATCH = re.compile(r"(?:^|(?<=[.!?\n]))[^.!?\n]*?[,.]?\s*\b(?:scratch that|delete that|strike that)\b[.,!]?\s*", re.I)
_CORRECT = re.compile(r"[,]?\s*\b(?:no wait|no,? wait|sorry|actually,? make (?:that|it)|make that|i mean|or rather|correction)\b[,]?\s+", re.I)
_WEEKDAY = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
_WEEKDAY_CORRECTION = re.compile(rf"\b{_WEEKDAY}[,.]?\s+actually[,]?\s+({_WEEKDAY})(?=[.!?]|$)", re.I)


def _apply_corrections(text: str) -> str:
    """Replace the words just before a spoken correction with the correction itself.
    The number of words replaced is the length of the correction (up to 4), which is
    right for the usual "at 5, make that 6" / "to Sam, no wait, to Priya"."""
    for _ in range(5):
        m = _CORRECT.search(text)
        if not m:
            break
        before, after = text[: m.start()], text[m.end():]
        fix = re.match(r"[^,.!?\n]+", after)
        if not fix or not before.strip():
            text = before + " " + after
            continue
        n = min(4, len(fix.group(0).split()))
        words = before.rstrip(" ,").split(" ")
        first_tok = fix.group(0).split()[0]
        if re.fullmatch(r"\d+(?::\d+)?(?:am|pm)?", first_tok, re.I):
            # "at 5, make that 6 tomorrow": swap the last number only, keep what follows.
            nums = [i for i, w in enumerate(words) if re.fullmatch(r"\d+(?::\d+)?(?:am|pm)?[,.]?", w, re.I)]
            if nums:
                words[nums[-1]] = first_tok
                text = " ".join(words) + " " + after[len(first_tok):].lstrip()
                continue
        # A correction that starts with the same word ("to Sam ... to Priya") replaces from that word.
        first = fix.group(0).split()[0].lower()
        for k in range(1, min(6, len(words)) + 1):
            if words[-k].lower().strip(",") == first:
                n = k
                break
        text = " ".join(words[:-n]) + " " + after
    return text


def clean(text: str) -> str:
    t = " " + " ".join(text.split()) + " "
    t = _FILLERS.sub("", t)
    t = _SCRATCH.sub("", t)
    t = _WEEKDAY_CORRECTION.sub(lambda match: match[1].capitalize(), t.strip())
    t = _apply_corrections(t)
    t = re.sub(r"\s*\bbullet(?: point)?\s+", "\n• ", t, flags=re.I)
    for pat, rep in _PUNCT:
        t = re.sub(pat, rep, t, flags=re.I)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r" ([,.!?:;])", r"\1", t)
    t = re.sub(r"([,.!?:;])(?=[A-Za-z])", r"\1 ", t)
    t = re.sub(r"[,]{2,}", ",", t)
    t = re.sub(r" *\n *", "\n", t).strip(" ")
    t = t.strip()
    # Capitalise the start of each sentence and line.
    t = re.sub(r"(^|[.!?]\s+|\n(?:• )?)([a-z])", lambda m: m.group(1) + m.group(2).upper(), t)
    return t


def focused_is_secure() -> bool:
    """True if the focused field is a password field (dictation never types into those)."""
    try:
        from onyx.tools.ui import _AS, _attr

        AS = _AS()
        sys_el = AS.AXUIElementCreateSystemWide()
        el = _attr(sys_el, "AXFocusedUIElement")
        return el is not None and _attr(el, "AXSubrole") == "AXSecureTextField"
    except Exception:
        return False


def insert(text: str) -> str:
    """Type the text into the focused field of the front app."""
    from onyx.mac.osa import frontmost_app
    from onyx.tools.ui import TERMINALS, _type_unicode, is_trusted

    if not text:
        return "Nothing to type."
    if not is_trusted():
        raise PermissionError("Dictation needs Accessibility access: allow ONYX in System Settings > Privacy & Security > Accessibility.")
    if focused_is_secure():
        raise PermissionError("That's a password field, so I won't type into it.")
    if frontmost_app() in TERMINALS:
        text = text.replace("\n", " ")  # a typed newline would run a command
    _type_unicode(text)
    return f"Typed {len(text)} characters."
