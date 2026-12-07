import base64
from email import policy
from email.parser import BytesParser

import pytest

from onyx import connectors, settings
from onyx.agent import fastpath
from onyx.agent.loop import Agent
from onyx.tools import contacts, maps, messaging, workspace
from onyx.tools.registry import REGISTRY, Risk


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ONYX_HOME", str(tmp_path))
    monkeypatch.setattr(workspace, "gmail_status", lambda max_age=60: "connected")
    yield tmp_path


def test_connector_tools_are_hidden_from_the_model():
    import onyx.tools as tools

    reg = tools.load_all()
    visible = set(reg.names())
    for c in connectors.CONNECTORS:
        for name in connectors.tools_for(c):
            assert name in REGISTRY._tools, name
            if name not in ("now_playing", "control_music", "send_text_message"):
                assert name not in visible, name


def test_route_offers_tools_only_for_mentioned_connectors():
    assert "gmail_unread" in connectors.route("any unread email?")
    assert "get_directions" in connectors.route("directions to the airport")
    assert "whatsapp_send" in connectors.route("WhatsApp Rahul")
    assert "play_playlist" in connectors.route("play my gym playlist")
    assert connectors.route("what's the weather") == []


def test_disabled_connector_is_not_routed_or_fast(monkeypatch):
    connectors.set_enabled("maps", False)
    assert settings.get("connectors") == {"maps": False}
    assert connectors.route("directions to the airport") == []
    assert fastpath.parse("directions to the airport") is None
    connectors.set_enabled("maps", True)
    assert fastpath.parse("directions to the airport").steps[0].tool == "get_directions"


def test_listing_reports_every_connector():
    rows = connectors.listing()
    assert [r["id"] for r in rows] == ["gmail", "music", "maps", "whatsapp"]
    assert all(r["enabled"] and r["state"] in ("ready", "limited", "setup") for r in rows)


def test_spoken_email_and_phone_digits(monkeypatch):
    assert contacts.spoken_email("alex at xyz dot mail") == "alex@xyz.mail"
    assert contacts.spoken_email("Alex.B@Example.org") == "alex.b@example.org"
    assert contacts.spoken_email("mom") is None
    monkeypatch.setattr(contacts, "_region_code", lambda: "91")
    assert contacts.phone_digits("98765 43210") == "919876543210"
    assert contacts.phone_digits("+1 (415) 555-0100") == "14155550100"


def test_send_mail_fast_path_builds_a_reviewable_email():
    plan = fastpath.parse("Send a mail to alex at xyz dot mail saying we have a meet on sunday", voice=True)
    [step] = plan.steps
    assert step.tool == "gmail_send"
    args = step.prepare(dict(step.args))
    assert args["to"] == "alex@xyz.mail"
    assert args["subject"] == "Meet on Sunday"
    assert args["body"].startswith("Hi Alex,\n\nWe have a meet on Sunday.\n\nBest,")
    assert REGISTRY.get("gmail_send").risk == Risk.DANGER


def test_search_mail_still_goes_to_the_model():
    assert fastpath.parse("search Gmail for my interview invitation") is None
    assert fastpath.parse("write an email to boss@corp.com about the report") is None


def test_message_and_maps_fast_paths():
    assert [(s.tool, s.args) for s in fastpath.parse("WhatsApp Rahul saying I'm on my way").steps] == \
        [("whatsapp_send", {"to": "Rahul", "text": "I'm on my way"})]
    # every message goes by WhatsApp: there is no iMessage or SMS path
    for q in ["text Mom saying I'll be home by 8", "Text Mom, I'll be home by 8", "message Mom saying I'll be home by 8"]:
        assert [(s.tool, s.args) for s in fastpath.parse(q).steps] == \
            [("whatsapp_send", {"to": "Mom", "text": "I'll be home by 8"})], q
    assert fastpath.parse("how do I get to Phoenix Mall by metro").steps[0].args == \
        {"destination": "Phoenix Mall", "mode": "transit"}
    assert fastpath.parse("find coffee near me").steps[0].args == {"query": "coffee"}
    assert REGISTRY.get("whatsapp_send").risk == Risk.DANGER


def test_music_fast_paths():
    cases = {"shuffle on": ("music_shuffle", {"on": True}), "repeat this song": ("music_repeat", {"mode": "one"}),
             "skip ahead 30 seconds": ("music_seek", {"seconds": 30}), "rewind 10 seconds": ("music_seek", {"seconds": -10}),
             "I love this song": ("favorite_song", {}), "play my gym playlist": ("play_playlist", {"name": "gym"})}
    for text, want in cases.items():
        s = fastpath.parse(text).steps[0]
        assert (s.tool, s.args) == want, text
    assert fastpath.parse("play Blinding Lights on Apple Music").steps[0].tool == "play_song"


def test_maps_urls():
    assert maps.directions_url("Pune Airport", mode="walking") == "maps://?daddr=Pune%20Airport&dirflg=w"
    g = maps.directions_url("Pune Airport", origin="Home", mode="cycling", app="Google Maps")
    assert g.startswith("https://www.google.com/maps/dir/?") and "travelmode=bicycling" in g and "origin=Home" in g


def test_whatsapp_draft_opens_prefilled_chat(monkeypatch):
    opened = []
    monkeypatch.setattr(contacts, "lookup", lambda name, limit=5: [contacts.Person("Rahul K", ["+91 98765 43210"])])
    monkeypatch.setattr(messaging.subprocess, "run", lambda cmd, **kw: opened.append(cmd))
    out = messaging.whatsapp_draft("Rahul", "On my way & late")
    assert "Rahul K" in out
    url = opened[0][-1]
    assert "919876543210" in url and "On%20my%20way%20%26%20late" in url


def test_gmail_reply_keeps_the_thread(monkeypatch):
    calls = []

    def fake(method, params=None, body=None):
        calls.append((method, params, body))
        if method.endswith("messages get"):
            return {"threadId": "t1", "payload": {"headers": [
                {"name": "From", "value": "Alex <alex@example.org>"}, {"name": "Subject", "value": "Plans"},
                {"name": "Message-ID", "value": "<m1@example.org>"}]}}
        return {"id": "sent"}

    monkeypatch.setattr(workspace, "_call", fake)
    assert workspace.gmail_reply("m1", "Sounds good") == "Replied to Alex."
    body = calls[-1][2]
    assert body["threadId"] == "t1"
    msg = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(body["raw"]))
    assert msg["Subject"] == "Re: Plans" and msg["In-Reply-To"] == "<m1@example.org>"


def test_gmail_send_without_account_opens_browser_compose(monkeypatch):
    monkeypatch.setattr(workspace, "_connected", lambda: False)
    opened = []
    monkeypatch.setattr(messaging.subprocess, "run", lambda cmd, **kw: opened.append(cmd))
    out = workspace.gmail_send("alex@xyz.mail", "Meet", "Hi")
    assert "Gmail in your browser" in out and "mail.google.com" in opened[0][-1]


class _LLM:
    def generate(self, *a, **k):
        raise AssertionError("not used")


def test_composer_edits_replace_arguments_before_running():
    import onyx.tools as tools

    seen = {}

    def confirm(what, why, tool="", args=None):
        seen.update(tool=tool, args=args)
        return {"to": "bob@example.org", "body": "Edited text", "bogus": "x"}

    sent = []
    agent = Agent(_LLM(), tools.load_all(), confirm=confirm,
                  mocks={"gmail_send": lambda to, subject, body: sent.append((to, subject, body)) or "Sent."})
    plan = fastpath.Plan([fastpath.Step(say="", tool="gmail_send",
                                        args={"to": "alex@xyz.mail", "subject": "Hi", "body": "Original"})])
    result = agent.run_plan("send it", plan)
    assert seen["tool"] == "gmail_send" and seen["args"]["body"] == "Original"
    assert sent == [("bob@example.org", "Hi", "Edited text")]
    assert result.calls[-1].ok


def test_plain_confirm_functions_still_work():
    import onyx.tools as tools

    agent = Agent(_LLM(), tools.load_all(), confirm=lambda what, why: False,
                  mocks={"gmail_send": lambda **kw: "Sent."})
    plan = fastpath.Plan([fastpath.Step(say="", tool="gmail_send", args={"to": "a@b.co", "subject": "s", "body": "b"})])
    assert agent.run_plan("send", plan).text == "Okay, I won't."


def test_inbox_fast_path_and_spoken_summary(monkeypatch):
    for text in ("any new emails?", "check my email", "do I have any unread mail", "what's in my inbox"):
        assert fastpath.parse(text).steps[0].tool == "gmail_unread", text

    def fake(method, params=None, body=None):
        if method.endswith("messages list"):
            return {"resultSizeEstimate": 12, "messages": [{"id": "a"}, {"id": "b"}]}
        return {"id": params["id"], "snippet": "hi", "payload": {"headers": [
            {"name": "From", "value": f"Sam {params['id']} <s@x.org>"}, {"name": "Subject", "value": "Lunch?"}]}}

    monkeypatch.setattr(workspace, "_call", fake)
    first = workspace.gmail_unread(2).splitlines()[0]
    assert first == "You have 12 unread emails. Latest from Sam a: “Lunch?”; Sam b: “Lunch?”."


def test_featured_artist_is_not_part_of_a_song_title():
    from onyx.tools.media import _title_key

    assert _title_key("Starboy (feat. Daft Punk)") == _title_key("Starboy")
    assert _title_key("WAIT FOR U [with Drake]") == "wait for u"
    assert _title_key("Starboy (Live)") != _title_key("Starboy")


def test_spoken_email_subject_and_greeting():
    from onyx.agent import fastpath

    for q in ["send a mail to rishi@example.com with subject test mail- Onyx saying Hey Hi rishi this is a test",
              "send a mail to rishi@example.com saying Hey Hi rishi this is a test with the subject test mail- Onyx",
              'email rishi@example.com, with the subject "test mail- Onyx", saying Hey Hi rishi this is a test']:
        step = fastpath.parse(q).steps[0]
        args = fastpath._resolve_email(dict(step.args))
        assert step.tool == "gmail_send"
        assert args["to"] == "rishi@example.com" and args["subject"] == "Test mail- Onyx", args
        assert args["body"].startswith("Hey Hi rishi this is a test.")  # no second "Hi Rishi," on top
    # "the subject" inside the message itself is not a subject line
    step = fastpath.parse("send a mail to alex@example.com saying the subject of the talk is AI").steps[0]
    assert step.args["message"] == "the subject of the talk is AI"


def _whatsapp_send_with(monkeypatch, states):
    """Run whatsapp_send against a scripted sequence of WhatsApp chat states (no app, nothing sent)."""
    import types

    from onyx.tools import messaging, ui

    pressed = []
    monkeypatch.setattr(messaging, "_open_whatsapp_chat", lambda to, text: ("Alex", True))
    monkeypatch.setattr(ui, "is_trusted", lambda prompt=False: True)
    monkeypatch.setattr(ui, "_AS", lambda: types.SimpleNamespace(AXUIElementPerformAction=lambda el, a: pressed.append(el)))
    monkeypatch.setattr("time.sleep", lambda s: None)
    seq = iter(states)
    monkeypatch.setattr(messaging, "_whatsapp_chat_state", lambda: next(seq, states[-1]))
    return messaging._whatsapp_send_in_app("9876543210", "Hi there"), pressed


def test_whatsapp_waits_for_the_chat_presses_send_and_confirms(monkeypatch):
    loading, typed, sent = None, ("box", "send", "Alex Rao", "Hi there"), ("box", None, "Alex Rao", "")
    out, pressed = _whatsapp_send_with(monkeypatch, [loading, loading, typed, sent])
    assert out == "Sent to Alex Rao on WhatsApp." and pressed == ["send"]


def test_whatsapp_never_claims_sent_when_unconfirmed(monkeypatch):
    typed = ("box", "send", "Alex Rao", "Hi there")
    out, pressed = _whatsapp_send_with(monkeypatch, [typed])  # the box never empties
    assert "couldn't confirm" in out and pressed == ["send"]
    other = ("box", "send", "Alex Rao", "something else")
    import time as _time
    clock = iter(range(0, 1000, 5))
    monkeypatch.setattr(_time, "monotonic", lambda: next(clock))
    out, pressed = _whatsapp_send_with(monkeypatch, [other])  # the chat never shows this message
    assert "nothing was sent" in out and pressed == []


def test_whatsapp_sends_through_the_shortcut_when_added(monkeypatch):
    from onyx.mac import shortcuts
    from onyx.tools import messaging

    runs = []
    monkeypatch.setattr("onyx.tools.contacts._region_code", lambda: "91")  # not the test machine's region
    monkeypatch.setattr(shortcuts, "installed", lambda name: True)
    monkeypatch.setattr(shortcuts, "run", lambda name, payload, timeout=30: runs.append((name, payload)) or "")
    monkeypatch.setattr(messaging, "_whatsapp_send_in_app", lambda *a: (_ for _ in ()).throw(AssertionError("opened the app")))
    assert messaging.whatsapp_send("9876543210", "Hi") == "Sent to 9876543210 on WhatsApp."
    assert runs == [("ONYX WhatsApp", {"to": "+919876543210", "text": "Hi"})]


def test_whatsapp_shortcut_sends_with_whatsapp_and_no_window():
    from onyx.mac.shortcuts import whatsapp_workflow

    send = whatsapp_workflow()["WFWorkflowActions"][-1]
    assert send["WFWorkflowActionIdentifier"] == "is.workflow.actions.sendmessage"
    params = send["WFWorkflowActionParameters"]
    assert params["IntentAppDefinition"]["BundleIdentifier"] == "net.whatsapp.WhatsApp" and params["ShowWhenRun"] is False


def test_send_text_message_goes_by_whatsapp(monkeypatch):
    from onyx.tools import messaging

    sent = []
    monkeypatch.setattr(messaging, "_send_whatsapp", lambda to, text: sent.append((to, text)) or "Sent to Mom on WhatsApp.")
    assert messaging.send_text_message("Mom", "Hi") == "Sent to Mom on WhatsApp."
    assert sent == [("Mom", "Hi")] and not hasattr(messaging, "text_service")
