"""Account-backed Google Workspace actions through the user's gws login."""

import base64
import json
import shutil
import subprocess
import time
from email.message import EmailMessage
from pathlib import Path

from onyx.tools.registry import Risk, tool


def gws_binary() -> str | None:
    return shutil.which("gws") or next((str(p) for p in (
        Path("/opt/homebrew/bin/gws"), Path("/usr/local/bin/gws")
    ) if p.is_file()), None)


_status_cache: dict = {}


def gmail_status(max_age: float = 60) -> str:
    """"connected", "login" (set up but signed out), "setup" (no Google OAuth client yet) or "missing" (no gws)."""
    now = time.monotonic()
    if _status_cache and now - _status_cache["at"] < max_age:
        return _status_cache["state"]
    binary = gws_binary()
    state = "missing"
    if binary:
        try:
            out = subprocess.run([binary, "auth", "status"], capture_output=True, text=True, timeout=8).stdout
            info = json.loads(out[out.index("{"):]) if "{" in out else {}
        except (OSError, subprocess.TimeoutExpired, ValueError):
            info = {}
        if info.get("auth_method", "none") != "none" or info.get("encrypted_credentials_exists") \
                or info.get("plain_credentials_exists"):
            state = "connected"
        elif info.get("client_config_exists"):
            state = "login"
        else:
            state = "setup"
    _status_cache.update(at=now, state=state)
    return state


def _call(method, params=None, body=None):
    from onyx import connectors

    if not connectors.enabled("gmail"):
        raise RuntimeError("Gmail is turned off in ONYX → Apps.")
    binary = gws_binary()
    if not binary:
        raise RuntimeError("Gmail isn't connected yet. Open ONYX → Apps → Gmail to connect it.")
    cmd = [binary, *method.split()]
    if params:
        cmd.extend(["--params", json.dumps(params)])
    if body:
        cmd.extend(["--json", json.dumps(body)])
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode:
        _status_cache.clear()
        if gmail_status() != "connected":
            raise RuntimeError("Gmail isn't connected yet. Open ONYX → Apps → Gmail to connect it.")
        raise RuntimeError("Google declined the request. Check your gws login, enabled API and account permissions.")
    return json.loads(result.stdout)


def _connected() -> bool:
    from onyx import connectors

    return connectors.enabled("gmail") and gmail_status() == "connected"


def _message(to, subject, body, *, reply_to: dict | None = None):
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    if reply_to:
        if reply_to.get("message_id"):
            msg["In-Reply-To"] = reply_to["message_id"]
            msg["References"] = (reply_to.get("references", "") + " " + reply_to["message_id"]).strip()
    msg.set_content(body)
    raw = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")}
    if reply_to and reply_to.get("thread_id"):
        raw["threadId"] = reply_to["thread_id"]
    return raw


def _browser_compose(to, subject, body) -> str:
    from onyx.tools.messaging import compose_gmail_in_brave

    compose_gmail_in_brave(to, subject, body)
    return "Gmail isn't connected to ONYX yet, so the email is open in Gmail in your browser. Press Send there."


@tool(Risk.CHANGE, hidden=True)
def gmail_draft(to: str, subject: str, body: str) -> str:
    """Save a draft in the user's connected Gmail account for review. Use an empty recipient if unspecified."""
    _check_header(to, subject)
    if not _connected():
        return _browser_compose(to, subject, body)
    result = _call("gmail users drafts create", {"userId": "me"}, {"message": _message(to, subject, body)})
    return "Saved in Gmail Drafts." if result.get("id") else "Couldn't verify that Gmail saved the draft."


@tool(Risk.DANGER, hidden=True)
def gmail_send(to: str, subject: str, body: str) -> str:
    """Send a Gmail message to the specified email address after confirmation."""
    _check_header(to, subject)
    if not _connected():
        return _browser_compose(to, subject, body)
    result = _call("gmail users messages send", {"userId": "me"}, _message(to, subject, body))
    return f"Sent to {to}." if result.get("id") else "Couldn't verify that Gmail sent the message."


@tool(Risk.READ, untrusted=True, hidden=True)
def gmail_search(query: str = "in:inbox") -> str:
    """Search Gmail using a Gmail query. Return up to five message IDs and previews."""
    messages = _call("gmail users messages list", {"userId": "me", "q": query, "maxResults": 5})
    lines = []
    for item in messages.get("messages", []):
        msg = _call("gmail users messages get", {"userId": "me", "id": item["id"], "format": "full",
                    "fields": "id,snippet,payload/headers"})
        headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
        lines.append(f'{msg["id"]} | {headers.get("from", "")} | {headers.get("subject", "")} | {msg.get("snippet", "")}')
    return "\n".join(lines) or "No matching Gmail messages."


@tool(Risk.CHANGE, hidden=True)
def create_google_doc(title: str) -> str:
    """Create a blank Google Doc and return its document ID."""
    return _call("docs documents create", body={"title": title})["documentId"]


@tool(Risk.CHANGE, hidden=True)
def append_google_doc(document_id: str, text: str) -> str:
    """Append text to an existing Google Doc by its document ID."""
    _call("docs documents batchUpdate", {"documentId": document_id}, {"requests": [
        {"insertText": {"endOfSegmentLocation": {}, "text": text}}]})
    return "Added the text to the Google Doc."


@tool(Risk.READ, untrusted=True, hidden=True)
def list_google_tasks() -> str:
    """List outstanding tasks in the default Google Tasks list."""
    result = _call("tasks tasks list", {"tasklist": "@default", "showCompleted": False, "maxResults": 100})
    return "\n".join(f'{item["id"]} | {item["title"]}' for item in result.get("items", [])) or "No outstanding tasks."


@tool(Risk.CHANGE, hidden=True)
def add_google_task(title: str) -> str:
    """Add a task to the user's default Google Tasks list."""
    result = _call("tasks tasks insert", {"tasklist": "@default"}, {"title": title})
    return "Added to Google Tasks." if result.get("id") else "Couldn't verify that Google saved the task."


@tool(Risk.READ, untrusted=True, hidden=True)
def read_gmail_message(message_id: str) -> str:
    """Read a Gmail message by the ID returned by gmail_search."""
    from email import policy
    from email.parser import BytesParser

    result = _call("gmail users messages get", {"userId": "me", "id": message_id, "format": "raw"})
    raw = result["raw"]
    message = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    part = message.get_body(preferencelist=("plain", "html"))
    content = part.get_content() if part else "(No readable body)"
    return f'From: {message.get("From", "")}\nSubject: {message.get("Subject", "")}\n{str(content)[:12000]}'


@tool(Risk.READ, untrusted=True, hidden=True)
def read_google_doc(document_id: str) -> str:
    """Read paragraphs of a Google Doc by its document ID."""
    result = _call("docs documents get", {"documentId": document_id})
    return "".join(run.get("textRun", {}).get("content", "")
                   for block in result.get("body", {}).get("content", [])
                   for run in block.get("paragraph", {}).get("elements", []))[:12000] or "No paragraph text found."


@tool(Risk.CHANGE, hidden=True)
def complete_google_task(task_id: str) -> str:
    """Mark a task from list_google_tasks complete by its exact ID."""
    result = _call("tasks tasks patch", {"tasklist": "@default", "task": task_id}, {"status": "completed"})
    return "Completed the task." if result.get("status") == "completed" else "Couldn't verify completion."


def _check_header(*values: str) -> None:
    if any("\n" in v or "\r" in v for v in values):
        raise ValueError("Email headers can't contain line breaks.")


def _headers(msg: dict) -> dict:
    return {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}


def _preview(ids: list[dict]) -> list[str]:
    lines = []
    for item in ids:
        msg = _call("gmail users messages get", {"userId": "me", "id": item["id"], "format": "metadata",
                    "metadataHeaders": ["From", "Subject", "Date"]})
        h = _headers(msg)
        sender = h.get("from", "").split("<")[0].strip().strip('"') or h.get("from", "")
        lines.append(f'{msg["id"]} | {sender} | {h.get("subject", "(no subject)")} | {msg.get("snippet", "")[:140]}')
    return lines


@tool(Risk.READ, untrusted=True, hidden=True)
def gmail_unread(limit: int = 5) -> str:
    """List the newest unread emails in the Gmail inbox: sender, subject and a preview.

    Args:
        limit: How many to list, at most 10.
    """
    found = _call("gmail users messages list", {"userId": "me", "q": "is:unread in:inbox",
                                                "maxResults": max(1, min(10, int(limit)))})
    total = found.get("resultSizeEstimate", 0)
    lines = _preview(found.get("messages", []))
    if not lines:
        return "No unread email in your inbox."
    count = total if total and total > len(lines) else len(lines)
    latest = []
    for line in lines[:3]:
        _, sender, subject, _ = (line.split(" | ", 3) + ["", "", "", ""])[:4]
        latest.append(f"{sender.split('@')[0].strip() or 'someone'}: “{subject.strip()[:70]}”")
    head = f"You have {count} unread email{'s' if count != 1 else ''}. Latest from " + "; ".join(latest) + "."
    return head + "\n" + "\n".join(lines)


@tool(Risk.DANGER, hidden=True)
def gmail_reply(message_id: str, body: str) -> str:
    """Reply to a Gmail message (by the ID from gmail_search or gmail_unread) in the same thread. Onyx asks first.

    Args:
        message_id: The message to answer.
        body: The reply text.
    """
    msg = _call("gmail users messages get", {"userId": "me", "id": message_id, "format": "metadata",
                "metadataHeaders": ["From", "Reply-To", "Subject", "Message-ID", "References"]})
    h = _headers(msg)
    to = h.get("reply-to") or h.get("from", "")
    subject = h.get("subject", "")
    if not subject.lower().startswith("re:"):
        subject = "Re: " + subject
    raw = _message(to, subject, body, reply_to={"thread_id": msg.get("threadId"), "message_id": h.get("message-id", ""),
                                                "references": h.get("references", "")})
    result = _call("gmail users messages send", {"userId": "me"}, raw)
    return f"Replied to {to.split('<')[0].strip()}." if result.get("id") else "Couldn't verify that Gmail sent the reply."


@tool(Risk.CHANGE, hidden=True)
def gmail_archive(message_id: str) -> str:
    """Archive a Gmail message (remove it from the inbox; it stays in All Mail).

    Args:
        message_id: The message ID from gmail_search or gmail_unread.
    """
    _call("gmail users messages modify", {"userId": "me", "id": message_id}, {"removeLabelIds": ["INBOX"]})
    return "Archived."
