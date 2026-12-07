"""WhatsApp messages and email. Sending is DANGER (always confirmed). Drafting an email
only opens a compose window; nothing leaves the Mac until the user hits Send."""

from __future__ import annotations

import subprocess
import urllib.parse

from onyx.mac.osa import MacError
from onyx.tools.registry import Risk, tool


@tool(Risk.DANGER)
def send_text_message(to: str, text: str) -> str:
    """Text someone on WhatsApp. Onyx asks the user to confirm before it sends.

    Args:
        to: Contact name or phone number (with country code).
        text: The message to send.
    """
    return _send_whatsapp(to, text)


@tool(Risk.CHANGE)
def draft_email(to: str, subject: str, body: str) -> str:
    """Open a new email in the default mail app with the fields filled in. It is not sent.

    Args:
        to: Recipient email address(es), comma separated.
        subject: Subject line.
        body: Email text.
    """
    query = urllib.parse.urlencode({"subject": subject, "body": body}, quote_via=urllib.parse.quote)
    url = f"mailto:{urllib.parse.quote(to, safe='@,')}?{query}"
    subprocess.run(["open", url], check=True, capture_output=True, timeout=15)
    return "The draft is open in your mail app. Nothing has been sent."



@tool(Risk.CHANGE, hidden=True)
def compose_gmail_in_brave(to: str, subject: str, body: str) -> str:
    """Open Gmail's compose page in Brave for the user to review. Requires a browser login to Gmail. Never sends."""
    query = urllib.parse.urlencode({"view": "cm", "fs": "1", "to": to, "su": subject, "body": body})
    subprocess.run(["open", "-a", "Brave Browser", "https://mail.google.com/mail/?" + query],
                   check=True, capture_output=True, timeout=15)
    return "Opened the Gmail compose link in Brave. Review the draft there."


# ---------------------------------------------------------------- WhatsApp

def _whatsapp_url(phone: str, text: str) -> tuple[str, bool]:
    """The chat link, and whether the WhatsApp app (not the web page) will open it."""
    from pathlib import Path

    from onyx.tools.contacts import phone_digits

    digits = phone_digits(phone)
    if Path("/Applications/WhatsApp.app").exists() or Path.home().joinpath("Applications/WhatsApp.app").exists():
        query = urllib.parse.urlencode({"phone": digits, "text": text}, quote_via=urllib.parse.quote)
        return f"whatsapp://send?{query}", True
    return f"https://wa.me/{digits}?" + urllib.parse.urlencode({"text": text}, quote_via=urllib.parse.quote), False


def _open_whatsapp_chat(to: str, text: str) -> tuple[str, bool]:
    from onyx import settings
    from onyx.tools.contacts import resolve

    name, phone = resolve(to, "phone")
    url, app = _whatsapp_url(phone, text)
    cmd = ["open", url] if app else ["open", "-a", settings.get("browser", "Brave Browser"), url]
    subprocess.run(cmd, check=True, capture_output=True, timeout=15)
    return name, app


@tool(Risk.CHANGE, hidden=True)
def whatsapp_draft(to: str, text: str) -> str:
    """Open a WhatsApp chat with the message typed in, for the user to send. Nothing is sent.

    Args:
        to: Contact name or phone number with country code.
        text: The message.
    """
    name, _ = _open_whatsapp_chat(to, text)
    return f"Your WhatsApp message to {name} is ready. Press Return in WhatsApp to send it."


def _whatsapp_chat_state() -> tuple[object, object, str, str] | None:
    """(compose box, Send button, chat name, typed text) of WhatsApp's open chat, through Accessibility.
    The Send button is None while the box is empty: WhatsApp shows the microphone button instead."""
    from AppKit import NSWorkspace

    from onyx.tools.ui import _AS, _attr

    AS = _AS()
    app = next((a for a in NSWorkspace.sharedWorkspace().runningApplications()
                if a.bundleIdentifier() == "net.whatsapp.WhatsApp"), None)
    if app is None:
        return None
    root = AS.AXUIElementCreateApplication(app.processIdentifier())
    AS.AXUIElementSetMessagingTimeout(root, 0.5)
    found: dict[str, object] = {}
    stack = [(w, 0) for w in (_attr(root, "AXWindows") or [])]
    while stack:
        el, depth = stack.pop()
        ident = _attr(el, "AXIdentifier") or ""
        if ident in ("ChatBar_ComposerTextView", "ChatBar_SendButton", "NavigationBar_HeaderViewButton"):
            found.setdefault(ident, el)
        if depth < 14:
            stack.extend((c, depth + 1) for c in (_attr(el, "AXChildren") or []))
    box, send = found.get("ChatBar_ComposerTextView"), found.get("ChatBar_SendButton")
    if box is None:
        return None
    header = found.get("NavigationBar_HeaderViewButton")
    name = str((_attr(header, "AXTitle") or _attr(header, "AXDescription") or "") if header is not None else "")
    return box, send, name.replace("\u200e", "").strip(), str(_attr(box, "AXValue") or "")


@tool(Risk.DANGER, hidden=True)
def whatsapp_send(to: str, text: str) -> str:
    """Send a WhatsApp message. Onyx asks the user to confirm before it sends.

    Args:
        to: Contact name or phone number with country code.
        text: The message.
    """
    return _send_whatsapp(to, text)


def _send_whatsapp(to: str, text: str) -> str:
    from onyx.mac import shortcuts
    from onyx.tools.contacts import phone_digits, resolve

    if shortcuts.installed(shortcuts.WHATSAPP_SHORTCUT):
        # WhatsApp's own background extension sends it: no window, no focus change.
        name, phone = resolve(to, "phone")
        try:
            shortcuts.run(shortcuts.WHATSAPP_SHORTCUT, {"to": "+" + phone_digits(phone), "text": text}, timeout=40)
        except Exception as e:
            raise MacError(f"WhatsApp didn't send it: {e}") from e
        return f"Sent to {name} on WhatsApp."
    return _whatsapp_send_in_app(to, text)


def _whatsapp_send_in_app(to: str, text: str) -> str:
    """Without the ONYX WhatsApp shortcut: open the chat in WhatsApp and press its Send button."""
    import time

    from onyx.tools.ui import _AS, is_trusted

    name, app = _open_whatsapp_chat(to, text)
    if not app:
        return f"WhatsApp isn't installed, so I opened the chat with {name} in your browser. Press Send there."
    if not is_trusted():
        return f"The WhatsApp chat with {name} is open with your message typed in. Press Return to send it."
    # WhatsApp can take several seconds to start and load the chat. Send only once the compose box
    # holds this message, with WhatsApp's own Send button (never a keystroke into whatever app is in
    # front), and say "sent" only when the box has emptied.
    want = " ".join(text.split())
    deadline = time.monotonic() + 20
    state = None
    while time.monotonic() < deadline:
        state = _whatsapp_chat_state()
        if state and state[1] is not None and " ".join(state[3].split()) == want:
            break
        state = None
        time.sleep(0.4)
    if state is None:
        return f"The WhatsApp chat with {name} didn't load in time, so nothing was sent. It's open now: press Return to send."
    box, send, chat, _ = state
    _AS().AXUIElementPerformAction(send, "AXPress")
    end = time.monotonic() + 4
    while time.monotonic() < end:
        now = _whatsapp_chat_state()
        if now and not now[3].strip():
            return f"Sent to {chat or name} on WhatsApp."
        time.sleep(0.3)
    return f"I pressed Send in WhatsApp but couldn't confirm it went to {chat or name}. Check the chat."
