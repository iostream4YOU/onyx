"""Dictation cleanup: fillers, spoken corrections, punctuation and lists."""

import pytest

from onyx.voice.dictation import clean


@pytest.mark.parametrize("said,typed", [
    ("um so I think we should uh meet at 5, actually make that 6 tomorrow", "So I think we should meet at 6 tomorrow"),
    ("send it to Sam no wait to Priya", "Send it to Priya"),
    ("call me at 3pm sorry 4pm", "Call me at 4pm"),
    ("hey team the launch is friday period scratch that the launch moved to monday period", "The launch moved to monday."),
    ("shopping list new line bullet point milk bullet point eggs bullet point bread", "Shopping list\n• Milk\n• Eggs\n• Bread"),
    ("what time works for you question mark", "What time works for you?"),
    ("I mean, this is great comma right question mark", "This is great, right?"),
    ("Hi Priya, I am running late. Can we move to 4?", "Hi Priya, I am running late. Can we move to 4?"),
    ("first line new paragraph second line", "First line\n\nSecond line"),
])
def test_cleanup(said, typed):
    assert clean(said) == typed


def test_insert_refuses_password_fields(monkeypatch):
    from onyx.voice import dictation

    monkeypatch.setattr("onyx.tools.ui.is_trusted", lambda prompt=False: True)
    monkeypatch.setattr(dictation, "focused_is_secure", lambda: True)
    with pytest.raises(PermissionError):
        dictation.insert("hunter2")
