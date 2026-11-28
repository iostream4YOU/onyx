import subprocess

import pytest

from onyx.safety.policy import Decision, Policy
from onyx.tools import apps, load_all, web


@pytest.fixture
def fake_apps(monkeypatch):
    installed = {"brave browser": "/Applications/Brave Browser.app", "google chrome": "/Applications/Google Chrome.app",
                 "safari": "/Applications/Safari.app", "textedit": "/System/Applications/TextEdit.app",
                 "terminal": "/System/Applications/Utilities/Terminal.app", "notes": "/System/Applications/Notes.app"}
    monkeypatch.setattr(apps, "installed_apps", lambda: installed)
    opened = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: opened.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    return opened


def test_search_on_brave_uses_brave_and_brave_search(fake_apps):
    out = web.search_web("best ramen in tokyo", browser="brave")
    assert fake_apps[-1] == ["open", "-a", "/Applications/Brave Browser.app",
                             "https://search.brave.com/search?q=best+ramen+in+tokyo"]
    assert "Brave Browser" in out


def test_search_in_default_browser_uses_google(fake_apps):
    web.search_web("weather pune")
    assert fake_apps[-1] == ["open", "https://www.google.com/search?q=weather+pune"]


def test_open_site_names_in_a_named_browser(fake_apps):
    web.open_url("youtube", browser="chrome")
    assert fake_apps[-1] == ["open", "-a", "/Applications/Google Chrome.app", "https://youtube.com"]


def test_typing_into_a_terminal_needs_approval(fake_apps):
    tools, pol = load_all(), Policy()
    t = tools.get("type_into_app")
    assert pol.evaluate(t, {"app": "TextEdit", "text": "hi"}, tainted=False).decision == Decision.ALLOW
    assert pol.evaluate(t, {"app": "terminal", "text": "rm -rf ~\n"}, tainted=False).decision == Decision.CONFIRM


def test_note_html_escapes_and_keeps_lines():
    from onyx.tools.notes import _note_html

    assert _note_html("Buy milk\n<b>call</b> mom\n") == "<div>Buy milk</div><div>&lt;b&gt;call&lt;/b&gt; mom</div>"


def test_search_is_allowed_on_untrusted_text_but_opening_links_is_not():
    tools, pol = load_all(), Policy()
    assert pol.evaluate(tools.get("search_web"), {"query": "selected text"}, tainted=True).decision == Decision.ALLOW
    assert pol.evaluate(tools.get("open_url"), {"url": "evil.example/?d=secret"}, tainted=True).decision == Decision.CONFIRM
