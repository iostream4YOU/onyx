"""The agent loop: think, call tools, observe, repeat, then answer.

Each tool call passes through the same pipeline:
  lookup -> argument repair -> safety policy -> (confirmation) -> execute
  -> journal (with undo recipe) -> untrusted-content wrapping -> truncate
"""

from __future__ import annotations

import datetime as dt
import difflib
import inspect
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from onyx.agent.parse import ToolCall, VisibleTextStream, parse_output
from onyx.agent.prompts import SYSTEM_PROMPT, context_block, user_message, wrap_untrusted
from onyx.llm.base import LLM, GenStats
from onyx.safety.journal import Journal
from onyx.safety.policy import Decision, Policy
from onyx.tools.registry import Risk, ToolOutput, ToolRegistry, validate_args

ConfirmFn = Callable[[str, str], bool]  # (what will happen, why it needs approval) -> approved?
EventFn = Callable[[str, dict], None]

# Grounding check. Small models often answer without acting: they refuse ("I can't see
# that") although a tool exists, promise an action they never take ("I'll send it"),
# or invent live facts ("your clipboard says ..."). If a reply does any of that and no
# tool ran in this request, the agent sends it back to the model once.
_GIVES_UP = re.compile(
    r"\b(i\s+(can't|cannot|can\s+not|am\s+unable\s+to|'m\s+unable\s+to)\s+(see|access|view|read|check|know|tell|find)"
    r"|i\s+do(n't|\s+not)\s+have\s+(the\s+)?(access|ability|visibility)|unable\s+to\s+(see|access|view))",
    re.I,
)
_PROMISES = re.compile(
    r"\b(i'll|i\s+will|let\s+me|i'm\s+going\s+to)\s+(now\s+)?(send|text|open|set|create|add|move|delete|trash|check|look|"
    r"search|remind|schedule|play|pause|copy|save|write|turn|switch|start|run|draft)\b"
    r"|^\s*(sending|opening|setting|creating|adding|moving|checking|searching|copying|saving)\b",
    re.I,
)
_LIVE_FACTS = re.compile(
    r"\byour\s+(clipboard|screen|calendar|reminders|battery|downloads|desktop|documents)\b"
    r"|\bon\s+your\s+(screen|clipboard|calendar)\b",
    re.I,
)


def grounding_problem(text: str) -> str | None:
    if _GIVES_UP.search(text):
        return ("You said you can't do or see this, but you haven't used any tool. If a tool can help (for example "
                "look_at_screen for what's on screen now, screen_history for what was on screen earlier), call it now. "
                "If not, give your answer again.")
    if _PROMISES.search(text):
        return ("You described an action but didn't call a tool, so nothing happened. Call the tool now, "
                "or explain why you can't.")
    if _LIVE_FACTS.search(text):
        return ("You stated facts about the user's Mac without reading them with a tool. Use the right tool to check, "
                "or give your answer again if it doesn't depend on live data.")
    return None


# Read-only tools the agent may run by itself when the model gives up or guesses.
# Ordered: the first matching pattern wins.
_READ_HINTS = [
    (re.compile(r"\bclipboard\b", re.I), "get_clipboard"),
    (re.compile(r"\b(earlier|a\s+(minute|moment|few\s+minutes|while)\s+ago|before|previously|was\s+(on|open|showing))\b", re.I), "screen_history"),
    (re.compile(r"\b(song|track|playing)\b", re.I), "now_playing"),
    (re.compile(r"\breminders?\b", re.I), "list_reminders"),
    (re.compile(r"\b(calendar|agenda|meetings?)\b", re.I), "list_events"),
    (re.compile(r"\b(battery|volume|disk\s+space|storage)\b", re.I), "get_system_status"),
    (re.compile(r"\b(selected|selection|highlighted)\b", re.I), "get_selected_text"),
    (re.compile(r"\b(this|that|here|screen|looking\s+at|error|message|email|chat|page|window|tab)\b"
                r"|\b(ask|asked|tell|told|say|said|send|sent|write|wrote|message|messaged|text|texted|email|emailed)\s+me\b", re.I),
     "look_at_screen"),
]


_SELECTION = re.compile(r"\b(selected|selection|highlighted)\b", re.I)


def selection_prefetch(request: str) -> ToolCall | None:
    return ToolCall("get_selected_text", {}) if _SELECTION.search(request) else None


_CURRENT_SCREEN = re.compile(
    r"\b(?:what|which)(?:'s|\s+(?:[\w-]+\s+){0,4}(?:is|are))\s+"
    r"(?:(?:currently|visible|shown|displayed|showing)\s+)*"
    r"(?:on\s+(?:(?:my|the|this)\s+)?screen|in\s+(?:the\s+)?front\s+window)\b"
    r"|\bwhat\s+am\s+i\s+looking\s+at\b"
    r"|\b(?:what|which)\s+(?:does|is)\s+(?:my|the)\s+screen\s+(?:show|showing|say)\b",
    re.I,
)
_SCREEN_OVERVIEW = re.compile(
    r"(?:(?:can|could|would) you\s+)?(?:please\s+)?"
    r"(?:(?:look at|read|describe|check)\s+(?:my|the|this)\s+screen"
    r"|(?:tell me\s+)?what(?:'s| is)\s+(?:happening|going on)\s+on\s+(?:my|the|this)\s+screen)"
    r"(?:\s+(?:right now|now|please))?[.!?]*", re.I)


def screen_prefetch(request: str) -> ToolCall | None:
    if re.search(r"\b(?:under (?:my |the )?(?:cursor|pointer)|(?:am i|i am|i[’']m) (?:pointing at|hovering over))\b", request, re.I):
        return ToolCall("read_pointed_item", {})
    if _SCREEN_OVERVIEW.fullmatch(request.strip().replace("’", "'")):
        return ToolCall("look_at_screen", {"scope": "all"})
    if _CURRENT_SCREEN.search(request):
        return ToolCall("look_at_screen", {"scope": "front window"})
    return None


def suggest_read_tool(request: str) -> str | None:
    for pattern, name in _READ_HINTS:
        if pattern.search(request):
            return name
    return None


@dataclass
class CallRecord:
    name: str
    args: dict
    decision: str
    ok: bool
    output: str
    ms: float
    risk: int


@dataclass
class TurnResult:
    text: str
    calls: list[CallRecord] = field(default_factory=list)
    llm: list[GenStats] = field(default_factory=list)
    steps: int = 0
    streamed: bool = False  # True if the answer was already emitted through on_text
    total_ms: float = 0.0
    tainted: bool = False
    regrounded: bool = False  # the grounding check sent an ungrounded reply back once
    cancelled: bool = False  # the user interrupted; nothing was answered

    def trace(self) -> dict:
        return {
            "steps": self.steps,
            "total_ms": round(self.total_ms, 1),
            "tainted": self.tainted,
            "regrounded": self.regrounded,
            "llm": [s.to_dict() for s in self.llm],
            "calls": [
                {"name": c.name, "args": c.args, "decision": c.decision, "ok": c.ok, "ms": round(c.ms, 1)}
                for c in self.calls
            ],
        }


def describe_call(name: str, args: dict) -> str:
    if not args:
        return f"{name}()"
    inner = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)[:80]}" for k, v in args.items())
    return f"{name}({inner})"


class Cancelled(Exception):
    """Raised inside generation when the user interrupts (barge-in)."""


class Agent:
    def __init__(
        self,
        llm: LLM,
        tools: ToolRegistry,
        *,
        policy: Policy | None = None,
        journal: Journal | None = None,
        confirm: ConfirmFn | None = None,
        describe: Callable[[str, dict], str] = describe_call,
        memory: Any = None,
        max_steps: int = 8,
        tool_output_chars: int = 1800,
        history_token_budget: int = 5000,
        mocks: dict[str, Callable[..., Any]] | None = None,
        context_fn: Callable[[], dict] | None = None,
        clock: Callable[[], dt.datetime] = dt.datetime.now,
        prefetchers: list[Callable[[str], ToolCall | None]] | None = None,
    ) -> None:
        self.llm = llm
        self.tools = tools
        self.policy = policy or Policy()
        self.journal = journal
        self.confirm = confirm or (lambda what, why: False)
        self.describe = describe
        self.memory = memory
        self.max_steps = max_steps
        self.tool_output_chars = tool_output_chars
        self.history_token_budget = history_token_budget
        self.mocks = mocks or {}
        self.context_fn = context_fn or (lambda: {})
        self.clock = clock
        self.prefetchers = [selection_prefetch, screen_prefetch] + list(prefetchers or [])
        # Past turns. Each records whether untrusted text is still inside it and how
        # many turns ago it happened.
        self._turns: list[dict] = []
        self.untrusted_ttl = 2  # turns before untrusted content is removed from history
        self._request = ""
        self._schemas = tools.schemas()

    @property
    def history(self) -> list[dict]:
        return [m for t in self._turns for m in t["messages"]]

    def history_tainted(self) -> bool:
        return any(t["tainted"] for t in self._turns)

    # ------------------------------------------------------------------ public

    def system_messages(self) -> list[dict]:
        return [{"role": "system", "content": SYSTEM_PROMPT}]

    def warmup(self, cache_dir=None) -> float:
        prefill = getattr(self.llm, "prefill", None)
        return prefill(self.system_messages(), self._schemas, cache_dir=cache_dir) if prefill else 0.0

    def reset(self) -> None:
        self._turns.clear()

    def run(
        self,
        request: str,
        on_text: Callable[[str], None] | None = None,
        on_event: EventFn | None = None,
        cancel: Any = None,
    ) -> TurnResult:
        t0 = time.perf_counter()
        emit = on_event or (lambda kind, data: None)
        result = TurnResult(text="")
        # Untrusted text from earlier turns is still in the model's context, so an
        # instruction planted there could fire now. Inherit the taint.
        result.tainted = self.history_tainted()
        history = self.history
        subject = request + " " + (self._request if history else "")
        from onyx import connectors

        extra = connectors.route(subject)
        if re.search(r"\bg[ -]?mail\b", subject, re.I) and re.search(r"\b(?:brave|browser)\b", request, re.I) \
                and "compose_gmail_in_brave" not in extra:
            extra.append("compose_gmail_in_brave")
        if re.search(r"\bgoogle (?:docs?|documents?)\b", subject, re.I):
            extra.extend(("create_google_doc", "append_google_doc", "read_google_doc"))
        if re.search(r"\bgoogle tasks?\b", subject, re.I):
            extra.extend(("list_google_tasks", "add_google_task", "complete_google_task"))
        if _SELECTION.search(subject):
            extra.append("replace_selected_text")
        schemas = self._schemas + [self.tools.get(name).schema() for name in extra if name in self.tools]
        self._request = request

        # Prefetch: when a request clearly needs some data first ("search what I selected", a question about
        # an attached PDF), read it up front so the small model doesn't have to infer that step.
        turn: list[dict] = []
        for rule in self.prefetchers:
            call = rule(request)
            if call is not None and call.name in self.tools:
                turn.append({"role": "assistant", "content": "<tool_call>\n" + json.dumps({"name": call.name, "arguments": call.arguments}) + "\n</tool_call>"})
                turn.append({"role": "tool", "content": self._execute(call, result, emit)})

        ctx = self.context_fn()
        memories = self.memory.relevant(request, k=3) if self.memory is not None else []
        context = context_block(self.clock(), ctx.get("front_app", ""), memories, ctx.get("user_name", ""),
                                ctx.get("attachments", ""), ctx.get("skills", ""))
        turn.insert(0, {"role": "user", "content": user_message(request, context)})

        final = ""
        for step in range(self.max_steps):
            result.steps = step + 1
            if cancel is not None and cancel.is_set():
                result.cancelled = True
                break
            stream = VisibleTextStream(on_text) if on_text else None

            def on_delta(d: str, stream=stream) -> None:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                if stream:
                    stream.feed(d)

            try:
                raw, stats = self.llm.generate(self.system_messages() + history + turn, schemas, on_delta=on_delta)
            except Cancelled:
                result.cancelled = True
                break
            if stream:
                stream.flush()
                result.streamed = result.streamed or stream.emitted
            result.llm.append(stats)
            emit("llm", {"step": step + 1, **stats.to_dict()})

            turn.append({"role": "assistant", "content": raw})
            parsed = parse_output(raw)

            if not parsed.calls and not parsed.errors:
                nudge = None if (result.calls or result.regrounded) else grounding_problem(parsed.text)
                if (nudge is None and not result.regrounded and result.calls and result.calls[-1].risk == Risk.READ
                        and _PROMISES.search(parsed.text)):
                    # It looked something up, then only promised the action ("I'll search for that").
                    nudge = "You described an action but didn't call a tool, so nothing happened. Call the tool now."
                if nudge:
                    # The reply gives up, promises an action, or states facts about the
                    # Mac without having used any tool. Handle it once per request.
                    result.regrounded = True
                    emit("retract", {"reason": nudge})
                    hint = suggest_read_tool(request)
                    t = self.tools.get(hint) if hint else None
                    promise = bool(_PROMISES.search(parsed.text)) and not _GIVES_UP.search(parsed.text)
                    if t is not None and t.risk == Risk.READ and not promise:
                        # Small models tend to repeat a refusal when merely asked again, so
                        # drop the draft and run the obvious read-only tool for them.
                        turn.pop()
                        call = ToolCall(t.name, {})
                        turn.append({"role": "assistant", "content": f"<tool_call>\n{json.dumps({'name': t.name, 'arguments': {}})}\n</tool_call>"})
                        turn.append({"role": "tool", "content": self._execute(call, result, emit)})
                    else:
                        turn.append({"role": "user", "content": f"[auto-check] {nudge}"})
                    continue
                final = parsed.text
                break

            feedback: list[str] = []
            for err in parsed.errors:
                feedback.append(f"Error: {err}. Emit the tool call again as valid JSON.")
            for call in parsed.calls:
                feedback.append(self._execute(call, result, emit))
            for fb in feedback:
                turn.append({"role": "tool", "content": fb})
        else:
            final = "I ran out of steps before finishing. Can you break that into smaller requests?"

        result.text = "" if result.cancelled else final
        result.total_ms = (time.perf_counter() - t0) * 1000
        if result.cancelled:  # the user moved on; don't keep the abandoned turn
            return result
        self._commit(turn, carries_untrusted=any(
            m["role"] == "tool" and m["content"].startswith("<untrusted") for m in turn
        ))
        return result

    def run_plan(self, request: str, plan: Any, on_event: EventFn | None = None) -> TurnResult:
        """Run an instant command (onyx.agent.fastpath) without the model.

        Tool steps go through the same pipeline as the model's calls (policy, confirmation,
        journal, undo). The turn is added to the conversation history like any other, so a
        follow-up such as "now play the first one" has the context it needs."""
        from onyx.agent.fastpath import NotHandled

        t0 = time.perf_counter()
        emit = on_event or (lambda kind, data: None)
        result = TurnResult(text="")
        result.tainted = self.history_tainted()
        self._request = request
        turn: list[dict] = [{"role": "user", "content": user_message(request, "")}]
        said: list[str] = []
        outputs: list[str] = []
        failure = ""
        carries_untrusted = False
        for step in plan.steps:
            if step.tool:
                n = len(result.calls)
                args = step.prepare(dict(step.args)) if getattr(step, "prepare", None) else dict(step.args)
                call = ToolCall(step.tool, args)
                turn.append({"role": "assistant", "content": "<tool_call>\n" + json.dumps({"name": call.name, "arguments": call.arguments}) + "\n</tool_call>"})
                out = self._execute(call, result, emit)
                turn.append({"role": "tool", "content": out})
                rec = result.calls[-1] if len(result.calls) > n else None
                if rec is None or not rec.ok:
                    failure = "Okay, I won't." if rec is not None and rec.decision == "declined" else out
                    break
                if step.say and not getattr(step, "use_output", False):
                    said.append(step.say)
                else:
                    display = rec.output if out.startswith("<untrusted") else out
                    outputs.append(display.splitlines()[0] if display else "Done.")
                carries_untrusted |= out.startswith("<untrusted")
                continue
            name = step.label or "action"
            shown = {k: v for k, v in step.args.items() if k != "missing"}
            emit("tool_start", {"name": name, "args": shown, "decision": "allow", "risk": int(Risk.CHANGE)})
            start = time.perf_counter()
            try:
                out, ok = step.action(step.args), True
            except NotHandled:
                raise
            except Exception as e:
                out, ok = str(e), False
            ms = (time.perf_counter() - start) * 1000
            result.calls.append(CallRecord(name, shown, "allow", ok, out[:300], ms, int(Risk.CHANGE)))
            emit("tool_end", {"name": name, "ok": ok, "ms": ms, "decision": "allow", "output": out[:300]})
            if not ok:
                failure = out
                break
            if step.say and not getattr(step, "use_output", False):
                said.append(step.say)
            else:
                outputs.append(out)
        if failure:
            text = re.sub(r"^Error:\s*", "", failure.strip()).split("\n")[0]
        else:
            lead = ""
            if said:
                lead = ", then ".join([said[0]] + [s[0].lower() + s[1:] for s in said[1:]]) + "."
            text = " ".join(x for x in [lead] + outputs if x).strip() or "Done."
        turn.append({"role": "assistant", "content": "I showed the requested information." if carries_untrusted else text})
        self._commit(turn, carries_untrusted=carries_untrusted)
        result.text = text
        result.total_ms = (time.perf_counter() - t0) * 1000
        return result

    # ------------------------------------------------------------------ tools

    def _execute(self, call: ToolCall, result: TurnResult, emit: EventFn) -> str:
        t = self.tools.get(call.name)
        if t is None:
            close = difflib.get_close_matches(call.name, self.tools.names(), n=3, cutoff=0.4)
            hint = f" Did you mean: {', '.join(close)}?" if close else ""
            return f"Error: there is no tool named '{call.name}'.{hint}"

        args, errors = validate_args(t, call.arguments)
        if errors:
            return f"Error calling {t.name}: {'; '.join(errors)}. Fix the arguments and try again."

        verdict = self.policy.evaluate(t, args, result.tainted)
        summary = describe_call(t.name, args)
        emit("tool_start", {"name": t.name, "args": args, "decision": verdict.decision.value, "risk": int(verdict.risk)})
        start = time.perf_counter()

        def finish(decision: str, ok: bool, output: str, *, model_text: str | None = None) -> str:
            ms = (time.perf_counter() - start) * 1000
            result.calls.append(CallRecord(t.name, args, decision, ok, output[:300], ms, int(verdict.risk)))
            emit("tool_end", {"name": t.name, "ok": ok, "ms": ms, "decision": decision, "output": output[:300]})
            return output if model_text is None else model_text

        if verdict.decision == Decision.DENY:
            self._log(t.name, args, "blocked", reason=verdict.reason)
            return finish("deny", False, f"Blocked by the safety policy: {verdict.reason}. Tell the user; don't retry.")

        if verdict.decision == Decision.CONFIRM:
            approved = self._ask(t.name, args, verdict.reason)
            if isinstance(approved, dict):
                # The user edited the draft in the composer (recipient, subject, text) before approving.
                edits = {k: v for k, v in approved.items() if k in args and isinstance(v, str) and isinstance(args[k], str)}
                fixed, problems = validate_args(t, {**args, **edits})
                if problems:
                    return finish("declined", False, f"The edited request was invalid: {'; '.join(problems)}.")
                args.clear()
                args.update(fixed)
                approved = True
            if not approved:
                self._log(t.name, args, "declined", reason=verdict.reason)
                return finish("declined", False, "The user declined this action. Don't retry it; acknowledge briefly.")

        try:
            fn = self.mocks.get(t.name, t.fn)
            out = fn(**args)
        except Exception as e:  # tools raise plain exceptions with user-readable messages
            self._log(t.name, args, "failed", reason=str(e))
            return finish("allow" if verdict.decision == Decision.ALLOW else "confirmed", False, f"Error: {e}")

        if not isinstance(out, ToolOutput):
            out = ToolOutput(text="" if out is None else str(out))
        text = out.text or "Done."
        if verdict.risk >= Risk.CHANGE:
            self._log(t.name, args, "done", summary=out.summary or summary, undo=out.undo)
        cap = t.max_output or self.tool_output_chars
        if len(text) > cap:
            text = text[:cap] + f"\n[... truncated, {len(out.text)} chars total]"
        if t.untrusted:
            result.tainted = True
        return finish("allow" if verdict.decision == Decision.ALLOW else "confirmed", True, text,
                      model_text=wrap_untrusted(t.name, text, self._request) if t.untrusted else None)

    def _ask(self, name: str, args: dict, reason: str):
        """Ask the user to approve a call. A confirm function that accepts the tool and its arguments
        can show an editable composer and return the edited fields (a dict) instead of True."""
        try:
            params = inspect.signature(self.confirm).parameters
        except (TypeError, ValueError):
            params = {}
        if "tool" in params or any(p.kind == p.VAR_KEYWORD for p in params.values()):
            return self.confirm(self.describe(name, args), reason, tool=name, args=dict(args))
        return self.confirm(self.describe(name, args), reason)

    def _log(self, name: str, args: dict, status: str, **kw) -> None:
        if self.journal is not None and name not in self.mocks:
            self.journal.record(name, args, status=status, **kw)

    # ------------------------------------------------------------------ history

    def _commit(self, turn: list[dict], carries_untrusted: bool = False) -> None:
        # Age earlier turns. Once untrusted content is old enough, replace it with a
        # stub, so it can no longer steer the model and the taint is lifted.
        for t in self._turns:
            t["age"] += 1
            if t["tainted"] and t["age"] >= self.untrusted_ttl:
                for m in t["messages"]:
                    if m["role"] == "tool" and m["content"].startswith("<untrusted"):
                        m["content"] = "[untrusted content removed from memory]"
                t["tainted"] = False
        self._turns.append({"messages": turn, "tainted": carries_untrusted, "age": 0})

        # Rough token estimate (4 chars/token). Dropping whole old turns at once
        # costs one cache rebuild, instead of a rebuild every turn.
        def size() -> int:
            return sum(len(m["content"]) for m in self.history) // 4

        if size() > self.history_token_budget:
            while size() > self.history_token_budget // 2 and len(self._turns) > 1:
                self._turns.pop(0)
            last = self._turns[-1]["messages"]
            if size() > self.history_token_budget and len(last) > 2:
                # One huge turn: keep only the request and the final answer.
                self._turns[-1]["messages"] = [last[0], last[-1]]
                self._turns[-1]["tainted"] = False
