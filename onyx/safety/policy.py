"""Decides, for every tool call, whether it runs, needs confirmation, or is blocked.

Three rules:
1. READ actions always run.
2. CHANGE actions run on their own, unless content that someone other than the
   user wrote (a file, web page, email, calendar invite, screen text) has entered
   the current turn. Then they need confirmation, because that content could
   carry injected instructions. This is taint tracking.
3. DANGER actions (send, run code, irreversible) always need confirmation.

A tool's guard can block a call outright (for example `rm -rf ~`).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from onyx.tools.registry import Risk, Tool


class Decision(str, Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    DENY = "deny"


@dataclass
class Verdict:
    decision: Decision
    reason: str
    risk: Risk


class Policy:
    def __init__(self, auto_approve_changes: bool = True) -> None:
        self.auto_approve_changes = auto_approve_changes

    def evaluate(self, t: Tool, args: dict, tainted: bool) -> Verdict:
        risk = t.risk_for(args)
        if t.guard is not None:
            reason = t.guard(args)
            if reason:
                return Verdict(Decision.DENY, reason, risk)
        if risk >= Risk.DANGER:
            return Verdict(Decision.CONFIRM, "this can't be undone or acts on your behalf", risk)
        if risk == Risk.CHANGE:
            if tainted and not t.taint_safe:
                return Verdict(
                    Decision.CONFIRM,
                    "this turn includes text from a file, page or app, which could contain injected instructions",
                    risk,
                )
            if not self.auto_approve_changes:
                return Verdict(Decision.CONFIRM, "auto-approve for changes is off", risk)
        return Verdict(Decision.ALLOW, "", risk)
