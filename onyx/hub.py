"""What the Hub window's Home and History pages show: your stats and everything ONYX has done."""

from __future__ import annotations

import statistics
import time


def _median(xs: list[float]) -> int:
    return round(statistics.median(xs)) if xs else 0


def overview(traces: list[dict] | None = None, dictations: list[dict] | None = None, now: float | None = None) -> dict:
    if traces is None:
        from onyx.app import load_traces

        try:
            traces = load_traces()
        except Exception:
            traces = []
    if dictations is None:
        from onyx.voice import profile

        dictations = profile.history(500)
    now = now or time.time()
    day = 86400

    def is_fast(t: dict) -> bool:
        return str(t.get("mode", "")).endswith("-fast")

    def used_model(t: dict) -> bool:
        return any((c or {}).get("prompt_tokens", 0) > 0 for c in (t.get("llm") or []) if isinstance(c, dict))

    # A trace that neither took the instant path nor ran the model is a leftover from a test with a
    # stand-in model (older test runs wrote to the real file). It isn't something you asked.
    agent = [t for t in traces if t.get("request") and (is_fast(t) or used_model(t))]
    fast = [t for t in agent if is_fast(t)]
    model = [t for t in agent if not is_fast(t)]
    words = sum(int(d.get("words", 0)) for d in dictations if d.get("ok", True))
    # Typing runs about 40 words a minute; speaking about 150. The difference is time you got back.
    saved_min = words / 40 - words / 150
    active_days = {time.strftime("%Y-%m-%d", time.localtime(t.get("ts", 0))) for t in agent + dictations}
    stats = {
        "requests": len(agent),
        "today": sum(1 for t in agent if now - t.get("ts", 0) < day),
        "instant": len(fast),
        "instant_share": round(100 * len(fast) / len(agent)) if agent else 0,
        "instant_ms": _median([t.get("total_ms", 0) for t in fast]),
        "model_ms": _median([t.get("total_ms", 0) for t in model]),
        "dictations": len(dictations),
        "words": words,
        "minutes_saved": round(saved_min),
        "active_days": len(active_days),
    }

    rows = []
    for t in agent[-300:]:
        calls = t.get("calls") or []
        rows.append({"ts": t.get("ts", 0), "kind": "agent", "request": t.get("request", ""),
                     "answer": t.get("answer", ""), "ms": round(t.get("total_ms", 0)),
                     "fast": str(t.get("mode", "")).endswith("-fast"),
                     "ok": all(c.get("ok", True) for c in calls),
                     "tools": [c.get("name", "") for c in calls][:6], "app": ""})
    for d in dictations[-300:]:
        rows.append({"ts": d.get("ts", 0), "kind": "dictation", "request": d.get("raw", ""), "answer": d.get("text", ""),
                     "ms": d.get("ms", 0), "fast": True, "ok": d.get("ok", True), "tools": [], "app": d.get("app", "")})
    rows.sort(key=lambda r: r["ts"], reverse=True)
    return {"stats": stats, "history": rows[:300]}
