"""Shell access. Always confirmed, and a guard blocks destructive or
credential-reading commands outright, even if the user would say yes."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from onyx.tools.registry import Risk, tool

BLOCKED = [
    (r"\bsudo\b", "uses sudo"),
    (r"\brm\s+(-\w*\s+)*(-\w*[rf]\w*\s+)+(/|~|\$HOME|\*)(\s|$|/\s*$)", "recursively deletes a top-level folder"),
    (r"\bmkfs\b|\bdiskutil\s+(erase|partition|zero)", "erases a disk"),
    (r"\bdd\b.*\bof=/dev/", "writes to a raw device"),
    (r":\(\)\s*\{.*\};\s*:", "is a fork bomb"),
    (r"(curl|wget)[^|]*\|\s*(ba|z)?sh\b", "pipes a download into a shell"),
    (r"\bsecurity\s+(find|dump|export)", "reads the keychain"),
    (r"\.ssh/|\.aws/|\.gnupg/|Keychains/|\.netrc", "touches credential files"),
    (r"\bcsrutil\b|\bspctl\s+--master-disable|\bnvram\b", "changes system security settings"),
    (r"\b(shutdown|reboot|halt)\b", "shuts down the Mac"),
    (r"\bchmod\s+-R\s+777\s+/", "opens permissions on the whole disk"),
    (r"\blaunchctl\s+(load|bootstrap|submit)", "installs a background service"),
    (r"\bcrontab\b", "changes scheduled jobs"),
]


def shell_guard(args: dict) -> str | None:
    cmd = str(args.get("command", ""))
    for pattern, why in BLOCKED:
        if re.search(pattern, cmd):
            return f"that command {why}"
    return None


@tool(Risk.DANGER, untrusted=True, guard=shell_guard)
def run_shell(command: str, timeout_seconds: int = 30) -> str:
    """Run a zsh command in the home folder and return its output. Always asks the user first.
    Use only when no other tool can do the job.

    Args:
        command: The command line to run.
        timeout_seconds: Stop it after this many seconds.
    """
    p = subprocess.run(
        ["/bin/zsh", "-c", command], capture_output=True, text=True, cwd=Path.home(), timeout=max(1, min(timeout_seconds, 120))
    )
    out = (p.stdout + ("\n" + p.stderr if p.stderr else "")).strip()
    return f"exit {p.returncode}\n{out[:4000]}" if out else f"exit {p.returncode} (no output)"
