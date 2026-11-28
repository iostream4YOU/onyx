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
