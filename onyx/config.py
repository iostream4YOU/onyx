"""Runtime settings. Everything can be overridden with ONYX_* environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MODEL = "mlx-community/Qwen3-4B-Instruct-2507-4bit"


def _setting(key: str, default):
    from onyx import settings

    return settings.get(key, default)


def _env_list(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [x.strip() for x in raw.split(",") if x.strip()]


@dataclass
class Config:
    model: str = field(default_factory=lambda: os.environ.get("ONYX_MODEL", DEFAULT_MODEL))
    # LoRA adapter adopted by self-learning (only if it beat the base model on held-out tasks).
    adapter: str = field(default_factory=lambda: os.environ.get("ONYX_ADAPTER") or _setting("adapter", ""))
    asr_model: str = field(default_factory=lambda: os.environ.get("ONYX_ASR_MODEL", "parakeet"))
    # Kokoro voice id (af_heart, bm_george, ...) or a macOS voice name. Set with `onyx voices --set`.
    voice: str = field(default_factory=lambda: os.environ.get("ONYX_VOICE") or _setting("voice", ""))
    wake_words: list[str] = field(default_factory=lambda: _env_list("ONYX_WAKE_WORDS") or ["onyx", "hey onyx"])
    home_city: str = field(default_factory=lambda: os.environ.get("ONYX_HOME_CITY", ""))
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("ONYX_HOME", Path.home() / ".onyx")))
    # File tools may only touch paths under this root. Benchmarks point it at a temp sandbox.
    files_root: Path = field(default_factory=Path.home)
    trusted_shortcuts: list[str] = field(default_factory=lambda: _env_list("ONYX_TRUSTED_SHORTCUTS"))
    # Keep a live view of the screen while Onyx runs (needs Screen Recording permission).
    # Continuous live view of the screen (for screen_history). Off by default to save memory and CPU;
    # look_at_screen still works on demand. Turned on with the eye icon.
    screen_watch: bool = field(default_factory=lambda: (os.environ["ONYX_SCREEN"] != "0") if "ONYX_SCREEN" in os.environ
                               else bool(_setting("screen_live", False)))

    max_steps: int = 8
    max_tokens: int = 400
    kv_bits: int = field(default_factory=lambda: int(os.environ.get("ONYX_KV_BITS", "8")))
    # The notch app loads the model on demand and unloads it after this many idle seconds (0 = keep it loaded).
    llm_idle_s: float = field(default_factory=lambda: float(os.environ.get("ONYX_LLM_IDLE", "300")))
    temperature: float = 0.3
    history_token_budget: int = 5000
    tool_output_chars: int = 1800
    # Reversible actions run without asking. Irreversible ones always ask.
    auto_approve_changes: bool = True

    def ensure_dirs(self) -> None:
        # One-time move from the old name (VELA) so memories, settings and history carry over.
        legacy = Path.home() / ".vela"
        if self.data_dir == Path.home() / ".onyx" and not self.data_dir.exists() and legacy.is_dir():
            legacy.rename(self.data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "backups").mkdir(exist_ok=True)

    @property
    def memory_db(self) -> Path:
        return self.data_dir / "memory.db"

    @property
    def journal_path(self) -> Path:
        return self.data_dir / "journal.jsonl"

    @property
    def traces_path(self) -> Path:
        return self.data_dir / "traces.jsonl"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"


_config: Config | None = None


def get_config() -> Config:
    global _config
    if _config is None:
        _config = Config()
        _config.ensure_dirs()
    return _config


def set_config(cfg: Config) -> Config:
    global _config
    _config = cfg
    cfg.ensure_dirs()
    return cfg
