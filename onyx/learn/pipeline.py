"""The self-learning loop.

    practice (self-play) ──► keep only attempts that pass their checks, first try, no corrections
                         ──► + successful real requests (opt-in, never leave the Mac)
                         ──► dataset: one example per ONYX reply (prompt masked)
                         ──► LoRA fine-tune on-device with MLX
                         ──► evaluate on OnyxBench + OnyxBench-Hard (never trained on)
                         ──► adopt only if it's at least as accurate AND better on something
                             (pass rate, steps, reply length); otherwise discard

This is rejection-sampling self-improvement (as in STaR) with an evaluation gate,
small enough to run on an 8 GB MacBook.
"""

from __future__ import annotations

import datetime as dt
import gc
import json
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from onyx.config import get_config


def learn_dir() -> Path:
    d = get_config().data_dir / "learning"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- data


def _clean_trajectory(messages: list[dict]) -> list[dict] | None:
    """Training targets should be the behaviour we want: no auto-check corrections, short spoken replies."""
    out = []
    for m in messages:
        if m["role"] == "user" and m["content"].startswith("[auto-check]"):
            return None  # needed a correction: not a clean first-try example
        out.append(dict(m))
    final = out[-1]
    if final["role"] == "assistant" and "<tool_call>" not in final["content"]:
        sentences = re.split(r"(?<=[.!?])\s+", final["content"].strip())
        if len(final["content"]) > 220 and len(sentences) > 2:
            final["content"] = " ".join(sentences[:2])
    return out


def to_examples(messages: list[dict], tools: list[dict]) -> list[dict]:
    """One example per assistant reply, so every step (tool call or answer) is learned with its context."""
    ex = []
    for i, m in enumerate(messages):
        if m["role"] == "assistant":
            ex.append({"messages": messages[: i + 1], "tools": tools})
    return ex


def record_real_turn(messages: list[dict], result) -> None:
    """Called after a real request when self-learning is on. Keeps only clean successes."""
    if result.cancelled or result.regrounded or not result.text:
        return
    if any((not c.ok) and c.decision not in ("declined",) for c in result.calls):
        return
    path = learn_dir() / "real.jsonl"
    with path.open("a") as f:
        f.write(json.dumps({"messages": messages, "ts": time.time()}) + "\n")


def selfplay(llm, tasks, log=print, temperature: float = 0.8, attempts: int = 2) -> list[list[dict]]:
    """Rejection sampling: sample at a higher temperature, keep the first attempt that passes.

    Attempts the grounding check had to fix by running the right read-only tool are kept too:
    their conversation already reads "request -> right tool -> answer" (the refused draft was
    removed), which is exactly what the model should learn to do on its own."""
    from mlx_lm.sample_utils import make_sampler

    from onyx.bench.runner import run_task

    base = get_config()
    saved = llm.sampler
    llm.sampler = make_sampler(temp=temperature, top_p=0.95, top_k=40)
    kept = []
    try:
        for i, t in enumerate(tasks, 1):
            traj, how = None, "dropped"
            for attempt in range(attempts):
                r = run_task(llm, t, base)
                if r["passed"] and max(r["steps"] or [9]) <= 4:
                    traj = _clean_trajectory(r["messages"])
                    if traj:
                        how = "kept (self-corrected)" if r["regrounded"] else ("kept" if attempt == 0 else f"kept on try {attempt + 1}")
                        break
            if traj:
                # Cases where the model's default was wrong are the most informative: weight them 3x.
                kept.extend([traj] * (3 if how != "kept" else 1))
            log(f"  practice {i:>3}/{len(tasks)} {how}  {t.id}")
    finally:
        llm.sampler = saved
    return kept


def write_dataset(trajectories: list[list[dict]], tools: list[dict], out: Path, seed: int = 0) -> dict:
    examples = [e for traj in trajectories for e in to_examples(traj, tools)]
    real = learn_dir() / "real.jsonl"
    n_real = 0
    if real.exists():
        for line in real.read_text().splitlines():
            msgs = json.loads(line)["messages"]
            examples += to_examples(msgs, tools)
            n_real += 1
    random.Random(seed).shuffle(examples)
    n_valid = max(2, len(examples) // 10)
    out.mkdir(parents=True, exist_ok=True)
    for name, part in (("valid", examples[:n_valid]), ("train", examples[n_valid:])):
        with (out / f"{name}.jsonl").open("w") as f:
            for e in part:
                f.write(json.dumps(e) + "\n")
    return {"examples": len(examples), "trajectories": len(trajectories), "real": n_real, "valid": n_valid}


# ---------------------------------------------------------------- training


def train(data: Path, adapter_dir: Path, iters: int, log=print) -> dict:
    """Prefix-cached LoRA (onyx.learn.lora) in a subprocess, so its memory is fully returned afterwards."""
    cfg = get_config()
    cmd = [sys.executable, "-m", "onyx.learn.lora", cfg.model, str(data), str(adapter_dir), str(iters)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    result: dict = {}
    for line in proc.stdout:
        line = line.rstrip()
        if line.startswith("RESULT "):
            result = json.loads(line[7:])
        elif re.search(r"step|prefix|Error|error|Traceback", line):
            log(line)
    if proc.wait() != 0 or not result:
        raise RuntimeError("LoRA training failed (see the log above)")
    return result


# ---------------------------------------------------------------- evaluation


@dataclass
class Score:
    passed: int
    total: int
    hard_passed: int
    hard_total: int
    mean_steps: float
    mean_tokens: float
    regrounded: int
    p50_ms: float

    @property
    def rate(self) -> float:
        return (self.passed + self.hard_passed) / max(1, self.total + self.hard_total)


def evaluate(llm, log=print, greedy: bool = False) -> Score:
    """Score on OnyxBench + OnyxBench-Hard. greedy=True (temperature 0) removes sampling noise,
    so two models can be compared fairly on identical conditions."""
    if greedy:
        from mlx_lm.sample_utils import make_sampler

        saved, llm.sampler = llm.sampler, make_sampler(temp=0.0)
        try:
            return evaluate(llm, log, greedy=False)
        finally:
            llm.sampler = saved
    from onyx.bench.runner import run_task
    from onyx.bench.tasks import TASKS
    from onyx.learn.tasks import HARD

    base = get_config()
    res, hard = [], []
    for t in TASKS:
        res.append(run_task(llm, t, base))
    for t in HARD:
        hard.append(run_task(llm, t, base))
    allr = res + hard
    ms = sorted(x for r in allr for x in r["request_ms"])
    s = Score(sum(r["passed"] for r in res), len(res), sum(r["passed"] for r in hard), len(hard),
              statistics.mean(x for r in allr for x in r["steps"]), statistics.mean(r["gen_tokens"] for r in allr),
              sum(1 for r in allr if r["regrounded"]), ms[len(ms) // 2] if ms else 0.0)
    failed = [r["id"] for r in allr if not r["passed"]]
    log(f"  OnyxBench {s.passed}/{s.total} · Hard {s.hard_passed}/{s.hard_total} · steps {s.mean_steps:.2f} · "
        f"tokens/task {s.mean_tokens:.0f} · corrections {s.regrounded} · p50 {s.p50_ms:.0f} ms · failed: {failed}")
    return s


def better(new: Score, old: Score) -> tuple[bool, str]:
    if new.passed < old.passed or new.hard_passed < old.hard_passed:
        return False, "it got a task wrong that the current model gets right"
    gains = []
    if new.hard_passed > old.hard_passed or new.passed > old.passed:
        gains.append(f"+{(new.passed + new.hard_passed) - (old.passed + old.hard_passed)} tasks")
    if new.mean_tokens < old.mean_tokens * 0.95:
        gains.append(f"{(1 - new.mean_tokens / old.mean_tokens):.0%} fewer tokens")
    if new.mean_steps < old.mean_steps - 0.05:
        gains.append(f"{old.mean_steps - new.mean_steps:.2f} fewer steps")
    if new.regrounded < old.regrounded:
        gains.append(f"{old.regrounded - new.regrounded} fewer corrections")
    return (bool(gains), ", ".join(gains) if gains else "no measurable improvement")


# ---------------------------------------------------------------- the loop


def _load(adapter: str | None):
    from onyx.agent.prompts import SYSTEM_PROMPT
    from onyx.llm.mlx_backend import MLXModel
    from onyx.tools import load_all

    cfg = get_config()
    llm = MLXModel(cfg.model, max_tokens=cfg.max_tokens, temperature=cfg.temperature, adapter_path=adapter)
    llm.prefill([{"role": "system", "content": SYSTEM_PROMPT}], load_all().schemas(), cache_dir=cfg.data_dir / "cache")
    return llm


def _release() -> None:
    """Return GPU memory. The caller must drop its own reference to the model first (llm = None)."""
    import mlx.core as mx

    gc.collect()
    mx.clear_cache()


def run(practice: int = 120, iters: int = 150, adopt: bool = True, log=print) -> dict:
    from onyx import settings
    from onyx.learn.tasks import practice_tasks
    from onyx.tools import load_all

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    work = learn_dir() / "runs" / stamp
    work.mkdir(parents=True, exist_ok=True)
    current = get_config().adapter or None
    report: dict = {"started": stamp, "base_adapter": current}

    log("1/4 Practising (self-play with rejection sampling)…")
    llm = _load(current)
    kept = selfplay(llm, practice_tasks(practice), log)
    log("    measuring the current model on held-out tasks…")
    before = evaluate(llm, log)
    llm = None
    _release()
    stats = write_dataset(kept, load_all().schemas(), work / "data")
    report.update(dataset=stats, before=asdict(before))
    (work / "partial.json").write_text(json.dumps(report, indent=2))  # lets `onyx learn --resume` finish this run
    log(f"2/4 Dataset: {stats['examples']} examples from {stats['trajectories']} practice runs + {stats['real']} real requests")

    log("3/4 Fine-tuning a LoRA adapter on this Mac…")
    adapter = work / "adapter"
    report["training"] = train(work / "data", adapter, iters, log)

    (work / "partial.json").write_text(json.dumps(report, indent=2))
    return finish(work, report, adopt, log)


def finish(work: Path, report: dict, adopt: bool = True, log=print) -> dict:
    """Step 4: evaluate the trained adapter and apply the gate. Also used to resume an interrupted run."""
    from onyx import settings

    before = Score(**report["before"])
    adapter = work / "adapter"
    log("4/4 Evaluating the new adapter on tasks it never saw…")
    llm = _load(str(adapter))
    after = evaluate(llm, log)
    llm = None
    _release()
    ok, why = better(after, before)
    report.update(after=asdict(after), adopted=bool(ok and adopt), verdict=why)
    if ok and adopt:
        settings.save("adapter", str(adapter))
        log(f"Adopted: {why}.")
    else:
        log(f"Kept the current model: {why}.")
    (work / "report.json").write_text(json.dumps(report, indent=2))
    (learn_dir() / "latest.json").write_text(json.dumps(report, indent=2))
    return report


_ = tempfile


def compare(work: Path, log=print) -> dict:
    """Base model vs this run's adapter, both greedy on the same 77 held-out tasks."""
    report = json.loads((work / "report.json").read_text()) if (work / "report.json").exists() else {}
    log("Greedy evaluation of the base model…")
    llm = _load(None)
    base = evaluate(llm, log, greedy=True)
    llm = None
    _release()
    log("Greedy evaluation of the adapter…")
    llm = _load(str(work / "adapter"))
    tuned = evaluate(llm, log, greedy=True)
    llm = None
    _release()
    ok, why = better(tuned, base)
    report["greedy"] = {"base": asdict(base), "adapter": asdict(tuned), "better": ok, "verdict": why}
    (work / "report.json").write_text(json.dumps(report, indent=2))
    (learn_dir() / "latest.json").write_text(json.dumps(report, indent=2))
    log(f"Greedy comparison: {'adapter is better' if ok else 'no clear win'}: {why}")
    return report
