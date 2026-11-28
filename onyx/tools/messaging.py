"""Messages and email. Sending is DANGER (always confirmed). Drafting an email
only opens a compose window; nothing leaves the Mac until the user hits Send."""

from __future__ import annotations

import subprocess
import urllib.parse

from onyx.mac.osa import applescript, q
from onyx.tools.registry import Risk, tool


@tool(Risk.DANGER)
def send_text_message(to: str, text: str) -> str:
    """Text someone: send a message through the Messages app (iMessage). Onyx asks the user to confirm before it sends.

    Args:
        to: Recipient phone number (with country code) or Apple ID email.
        text: The message to send.
    """
    script = f"""
    tell application "Messages"
        set svc to 1st account whose service type = iMessage
        send {q(text)} to participant {q(to)} of svc
    end tell"""
    applescript(script, timeout=20)
    return f"Sent to {to}."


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


_ = applescript, q
