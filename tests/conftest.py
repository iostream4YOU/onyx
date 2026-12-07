import pytest

from onyx import runtime
from onyx.config import Config, get_config, set_config
from onyx.memory.store import MemoryStore
from onyx.safety.journal import Journal


@pytest.fixture
def sandbox(tmp_path):
    """Point Onyx's file tools, memory and journal at a temp folder."""
    old = get_config()
    home = tmp_path / "home"
    for d in ("Desktop", "Documents", "Downloads"):
        (home / d).mkdir(parents=True)
    cfg = set_config(Config(data_dir=tmp_path / "data", files_root=home))
    mem, jr = MemoryStore(cfg.memory_db), Journal(cfg.journal_path)
    runtime.override(mem, jr)
    yield home, mem, jr
    set_config(old)


@pytest.fixture(autouse=True)
def _keep_traces_out_of_the_real_log(tmp_path, monkeypatch):
    """Requests run by tests must not land in the user's ~/.onyx/traces.jsonl."""
    from onyx import app

    real = app.write_trace
    monkeypatch.setattr(app, "write_trace",
                        lambda request, result, extra=None, cfg=None:
                        real(request, result, extra, cfg or Config(data_dir=tmp_path)))


@pytest.fixture(autouse=True)
def _keep_tests_off_the_real_settings(tmp_path, monkeypatch):
    """Tests must not read or write the user's ~/.onyx (settings, dictation history)."""
    monkeypatch.setenv("ONYX_HOME", str(tmp_path / "onyx_home"))
