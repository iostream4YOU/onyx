"""`onyx doctor`: checks models and macOS permissions. Only the microphone test can
show a macOS prompt (the first time); everything else just reads the status."""

from __future__ import annotations

import platform
import subprocess
import tempfile
from pathlib import Path

from onyx.config import get_config


def _cached(repo: str) -> bool:
    from huggingface_hub import snapshot_download

    try:
        snapshot_download(repo, local_files_only=True)
        return True
    except Exception:
        return False


def _cached_file(repo: str, filename: str) -> bool:
    from huggingface_hub import hf_hub_download

    try:
        hf_hub_download(repo, filename, local_files_only=True)
        return True
    except Exception:
        return False


def run_checks() -> list[tuple[bool, str, str]]:
    cfg = get_config()
    out: list[tuple[bool, str, str]] = []

    chip = platform.machine()
    ram = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout or 0) / 2**30
    out.append((chip == "arm64", "Apple Silicon", f"{chip}, {ram:.0f} GB RAM" + ("" if chip == "arm64" else " (MLX needs Apple Silicon)")))

    ok = _cached(cfg.model)
    out.append((ok, "Language model", cfg.model if ok else f"not downloaded: run  hf download {cfg.model}"))
    asr_repo = f"Systran/faster-whisper-{cfg.asr_model}"
    ok = _cached(asr_repo)
    out.append((ok, "Speech model", asr_repo if ok else "downloads automatically on first `onyx voice`"))

    try:
        import numpy as np
        import sounddevice as sd

        dev = sd.query_devices(kind="input")
        rec = sd.rec(int(0.4 * 16000), samplerate=16000, channels=1, dtype="float32")
        sd.wait()
        level = float(np.abs(rec).max())
        ok = level > 0
        out.append((ok, "Microphone", f"{dev['name']}" if ok else "silent: allow the microphone in Privacy & Security > Microphone"))
    except Exception as e:
        out.append((False, "Microphone", str(e)[:100]))

    try:
        from onyx.tools.ui import is_trusted

        ok = is_trusted(prompt=False)
        out.append((ok, "Accessibility", "granted" if ok else "needed for read_screen/click/type: Privacy & Security > Accessibility"))
    except Exception as e:
        out.append((False, "Accessibility", str(e)[:100]))

    try:
        from onyx.vision.live import has_permission

        ok = has_permission()
        out.append((ok, "Screen Recording", "granted: live screen view works" if ok else
                    "needed for the live screen view: Privacy & Security > Screen & System Audio Recording"))
    except Exception as e:
        out.append((False, "Screen Recording", str(e)[:100]))

    try:
        import EventKit

        names = {0: "not asked yet (asked on first use)", 1: "restricted", 2: "denied: Privacy & Security", 3: "granted", 4: "write-only"}
        for ent, label in ((0, "Calendar"), (1, "Reminders")):
            st = int(EventKit.EKEventStore.authorizationStatusForEntityType_(ent))
            out.append((st in (0, 3), label, names.get(st, str(st))))
    except Exception as e:
        out.append((False, "Calendar", str(e)[:100]))

    from onyx.voice.neural_tts import DEFAULT_VOICE, MODEL_FILE, REPO, VOICES, is_kokoro_voice

    voice = cfg.voice or DEFAULT_VOICE
    if is_kokoro_voice(voice):
        ok = _cached_file(REPO, MODEL_FILE)
        out.append((ok, "Voice", f"Kokoro neural voice: {VOICES.get(voice, voice)}" if ok
                    else "neural voice model not downloaded yet (downloads on first use, ~330 MB)"))
    else:
        out.append((True, "Voice", f"macOS voice {voice}"))

    try:
        from onyx.memory.store import MemoryStore

        with tempfile.TemporaryDirectory() as d:
            MemoryStore(Path(d) / "t.db").add("test")
        out.append((True, "Memory (SQLite FTS5)", str(cfg.memory_db)))
    except Exception as e:
        out.append((False, "Memory (SQLite FTS5)", str(e)[:100]))

    out.append((True, "Data folder", f"{cfg.data_dir} (journal, memory, traces, prompt cache)"))
    out.append((True, "Automation", "macOS asks the first time Onyx controls an app (System Events, Messages, Spotify...)"))
    return out
