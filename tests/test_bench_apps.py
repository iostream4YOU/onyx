import pytest

from onyx.agent.loop import CallRecord
from onyx.bench.runner import MOCKS
from onyx.bench.tasks import TASKS, Ctx, called
from onyx.mac.osa import MacError
from onyx.tools import apps, load_all


def test_bench_is_well_formed():
    ids = [t.id for t in TASKS]
    assert len(ids) >= 40 and len(ids) == len(set(ids))
    tools = load_all()
    for name in MOCKS:
        assert name in tools, f"mock for unknown tool {name}"


def test_called_check():
    rec = CallRecord("open_app", {"name": "Spotify"}, "allow", True, "", 1.0, 1)
    ctx = Ctx(["ok"], [rec], [], None)
    assert called("open_app", name="spotify")(ctx)[0]
    assert not called("open_app", name="safari")(ctx)[0]


def test_app_matching(monkeypatch):
    fake = {"google drive": "/Applications/Google Drive.app", "calendar": "/System/Applications/Calendar.app",
            "visual studio code": "/Applications/Visual Studio Code.app", "notes": "/System/Applications/Notes.app"}
    monkeypatch.setattr(apps, "installed_apps", lambda: fake)
    assert apps.resolve_app("calender")[0] == "Calendar"  # mis-hearing is fixed
    assert apps.resolve_app("vs code")[0] == "Visual Studio Code"  # alias
    with pytest.raises(MacError):
        apps.resolve_app("chrome")  # alias to a missing app must not fall back to Google Drive
    with pytest.raises(MacError):
        apps.resolve_app("spotify")
