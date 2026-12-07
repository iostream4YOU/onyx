import base64
from email import policy
from email.parser import BytesParser

import pytest

from onyx.agent.loop import screen_prefetch
from onyx.tools import workspace
from onyx.tools.registry import Risk


def test_gmail_draft_creates_reviewable_message(monkeypatch):
    calls = []

    def fake(method, params, body):
        calls.append((method, params, body))
        return {"id": "draft-1"}

    monkeypatch.setattr(workspace, "_call", fake)
    monkeypatch.setattr(workspace, "_connected", lambda: True)
    assert workspace.gmail_draft("friend@example.org", "Café", "Friday at 4?") == "Saved in Gmail Drafts."
    [(method, params, body)] = calls
    assert method == "gmail users drafts create"
    assert params == {"userId": "me"}
    msg = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(body["message"]["raw"]))
    assert msg["Subject"] == "Café" and msg.get_content().strip() == "Friday at 4?"
    assert workspace.gmail_send.__onyx_tool__.risk == Risk.DANGER
    with pytest.raises(ValueError):
        workspace.gmail_draft("friend@example.org\nBcc: stranger@example.org", "Hi", "Hello")
    assert len(calls) == 1


def test_pointed_request_reads_pointer():
    assert screen_prefetch("What am I pointing at?").name == "read_pointed_item"


def test_search_gmail_never_routes_to_public_web():
    from onyx.agent.fastpath import parse

    assert parse("search Gmail for my interview invitation") is None


def test_browser_compose_preserves_fields(monkeypatch):
    from urllib.parse import parse_qs, urlsplit
    from onyx.tools import messaging

    commands = []
    monkeypatch.setattr(messaging.subprocess, "run", lambda args, **kwargs: commands.append(args))
    messaging.compose_gmail_in_brave("friend@example.org", "A & B", "Can we meet?\nThanks!")
    [command] = commands
    assert command[:3] == ["open", "-a", "Brave Browser"]
    url = urlsplit(command[3])
    assert url.hostname == "mail.google.com"
    fields = parse_qs(url.query)
    assert fields["body"] == ["Can we meet?\nThanks!"]
    assert fields["su"] == ["A & B"]
