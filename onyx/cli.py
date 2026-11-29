"""Command line interface: `onyx chat`, `onyx voice`, `onyx ask`, `onyx doctor`, ..."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time

os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from rich.console import Console  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.table import Table  # noqa: E402

from onyx import __version__, runtime  # noqa: E402
from onyx.config import get_config  # noqa: E402

console = Console(highlight=False)
RISK_STYLE = {0: "dim", 1: "cyan", 2: "bold yellow"}
YES = re.compile(r"\b(yes|yeah|yep|yup|sure|do it|go ahead|confirm|okay|ok|send it|please do)\b", re.I)
NO = re.compile(r"\b(no|nope|don't|do not|stop|cancel|never mind|wait)\b", re.I)


# ---------------------------------------------------------------- shared UI


def on_event(kind: str, d: dict) -> None:
    if kind == "tool_start":
        args = ", ".join(f"{k}={v!r}"[:60] for k, v in d["args"].items())
        console.print(f"  [{RISK_STYLE[d['risk']]}]→ {d['name']}({args})[/]")
    elif kind == "tool_end":
        if d["decision"] == "declined":
            console.print("    [yellow]✗ declined[/]")
        elif d["decision"] == "deny":
            console.print(f"    [red]⛔ blocked:[/] {d['output'][:120]}")
        elif not d["ok"]:
            console.print(f"    [red]✗ {d['output'][:160]}[/]")
        else:
            console.print(f"    [green]✓[/] [dim]{d['ms']:.0f} ms[/]")


def typed_confirm(what: str, why: str) -> bool:
    console.print(Panel(f"[bold]{what}[/]\n[dim]Needs approval because {why}.[/]", title="Approve?", border_style="yellow"))
    try:
        ans = console.input("[yellow]Allow? [y/N] [/]").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return ans in ("y", "yes")


def load_agent(confirm):
    from onyx.app import build_agent

    cfg = get_config()
    with console.status(f"Loading {cfg.model.split('/')[-1]} on the GPU..."):
        t0 = time.perf_counter()
        agent = build_agent(confirm)
        load_s = time.perf_counter() - t0
    with console.status("Warming up (system prompt + tools)..."):
        ms = agent.warmup(cache_dir=cfg.data_dir / "cache")
    src = "loaded from disk" if getattr(agent.llm, "last_prefill_from_disk", False) else "computed and saved"
    console.print(f"[dim]Model {load_s:.1f}s · prompt cache {ms / 1000:.1f}s ({src}) · {len(agent.tools)} tools[/]")
    return agent


def start_screen(args) -> None:
    """Open the live screen view in the background, if enabled."""
    if getattr(args, "no_screen", False) or not get_config().screen_watch:
        console.print("[dim]Screen: off[/]")
        return
    from onyx.vision.live import get_watcher

    w = get_watcher()
    try:
        w.start()
        w.first_state.wait(4)
        console.print(f"[dim]Screen: {w.status()} · password managers are never read[/]")
    except PermissionError as e:
        console.print(f"[yellow]Screen: off.[/] {e}")
    except Exception as e:
        console.print(f"[yellow]Screen: off ({e}).[/]")


class Printer:
    """Streams the visible reply to the terminal."""

    def __init__(self) -> None:
        self.started = False
        self.mid_line = False

    def __call__(self, delta: str) -> None:
        if not self.mid_line:
            console.print("[bold magenta]Onyx:[/] " if not self.started else "      ", end="")
            self.started = self.mid_line = True
        sys.stdout.write(delta)
        sys.stdout.flush()

    def break_line(self) -> None:
        if self.mid_line:
            sys.stdout.write("\n")
            self.mid_line = False

    def end(self, result) -> None:
        if self.started:
            self.break_line()
        elif result.text:
            console.print(f"[bold magenta]Onyx:[/] {result.text}")
        s = result.llm[0] if result.llm else None
        if s:
            console.print(
                f"[dim]  {result.total_ms / 1000:.1f}s · {result.steps} step(s) · first token {s.ttft_ms:.0f} ms · "
                f"{s.gen_tps:.0f} tok/s · cache {s.cached_tokens}/{s.prompt_tokens}[/]"
            )


def run_turn(agent, text: str, speaker=None, extra: dict | None = None):
    from onyx.app import write_trace

    pr = Printer()

    def on_text(delta: str) -> None:
        pr(delta)
        if speaker is not None:
            speaker.feed(delta)

    def events(kind: str, d: dict) -> None:
        if kind == "retract":  # grounding check rejected the draft reply
            if speaker is not None:
                speaker.stop()
            pr.break_line()
            console.print("[dim]  ↺ answered without checking; using a tool instead[/]")
            return
        if kind.startswith("tool"):
            pr.break_line()
        on_event(kind, d)

    result = agent.run(text, on_text=on_text, on_event=events)
    pr.end(result)
    if speaker is not None:
        if result.streamed:
            speaker.flush()
        elif result.text:
            speaker.say(result.text)
    write_trace(text, result, extra)
    return result


# ---------------------------------------------------------------- commands


def cmd_chat(args) -> None:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import FileHistory

    speaker = None
    if args.speak:
        from onyx.voice.tts import Speaker

        speaker = Speaker(get_config().voice)
    console.print(f"[bold magenta]Onyx {__version__}[/] [dim]· everything runs on this Mac · /help for commands[/]")
    agent = load_agent(typed_confirm)
    start_screen(args)
    session = PromptSession(history=FileHistory(str(get_config().data_dir / "prompt_history")))
    while True:
        try:
            text = session.prompt("\nyou › ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text.startswith("/"):
            c = text[1:].split()[0].lower()
            if c in ("quit", "exit", "q"):
                break
            if c == "undo":
                console.print(runtime.journal().undo_last())
            elif c == "reset":
                agent.reset()
                console.print("[dim]Conversation cleared.[/]")
            elif c == "log":
                cmd_log(argparse.Namespace(n=10))
            elif c == "memory":
                cmd_memory(None)
            elif c == "attach":
                attach(text.split(maxsplit=1)[1:] if " " in text else [])
            elif c == "screen":
                from onyx.vision.live import get_watcher

                w = get_watcher()
                console.print(f"[dim]Screen: {w.status()}[/]\n{w.timeline(5)}")
            else:
                console.print("/attach <file>  /undo  /log  /memory  /screen  /reset  /quit")
            continue
        if speaker is not None:
            speaker.stop()
        run_turn(agent, text, speaker)


def attach(paths) -> None:
    for p in paths or []:
        with console.status(f"Reading {p}…"):
            try:
                doc = runtime.attachments().add(p)
                console.print(f"[dim]📎 {doc.summary()}[/]")
            except Exception as e:
                console.print(f"[red]Couldn't read {p}: {e}[/]")


def cmd_ask(args) -> None:
    agent = load_agent(typed_confirm if sys.stdin.isatty() else (lambda w, y: False))
    attach(args.attach)
    speaker = None
    if args.speak:
        from onyx.voice.tts import Speaker

        speaker = Speaker(get_config().voice)
    run_turn(agent, " ".join(args.request), speaker)
    if speaker is not None:
        speaker.wait()


def _cue() -> None:
    subprocess.Popen(["afplay", "/System/Library/Sounds/Tink.aiff"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cmd_voice(args) -> None:
    from onyx.tools.apps import installed_apps
    from onyx.voice.asr import Transcriber, strip_wake_word
    from onyx.voice.mic import Mic
    from onyx.voice.tts import Speaker

    cfg = get_config()
    console.print(f"[bold magenta]Onyx {__version__}[/] [dim]· voice mode · everything runs on this Mac[/]")
    speaker = Speaker(cfg.voice)
    mic = Mic()
    with console.status("Loading speech recognition..."):
        apps = sorted({p.split("/")[-1].removesuffix(".app") for p in installed_apps().values()})
        asr = Transcriber(cfg.asr_model, extra_vocab=apps)

    def listen(timeout: float | None) -> tuple[str, float]:
        audio = mic.record(start_timeout=timeout, on_start=lambda: console.print("[dim]  listening…[/]"))
        if audio is None:
            return "", 0.0
        return asr.transcribe(audio)

    def voice_confirm(what: str, why: str) -> bool:
        console.print(Panel(f"[bold]{what}[/]\n[dim]Needs approval because {why}.[/]", title="Approve?", border_style="yellow"))
        speaker.say(f"Should I {what}? Say yes or no.")
        speaker.wait()
        _cue()
        heard, _ = listen(6)
        console.print(f"[dim]  heard: {heard or '(nothing)'}[/]")
        ok = bool(YES.search(heard)) and not NO.search(heard)
        speaker.say("Okay." if ok else "Cancelled.")
        return ok

    agent = load_agent(voice_confirm)
    start_screen(args)
    speaker.say("Onyx is ready.")
    if args.hands_free:
        console.print(f"[green]Hands-free.[/] Start with “{cfg.wake_words[0].title()}”, e.g. “Onyx, what's on my calendar today?”. Ctrl-C to quit.")
    else:
        console.print("[green]Press Enter, then speak.[/] Or type a request. Ctrl-C to quit.")

    follow_up_until = 0.0
    while True:
        try:
            if args.hands_free:
                speaker.wait()
                heard, asr_ms = listen(None)
                if not heard:
                    continue
                request = heard if time.perf_counter() < follow_up_until else strip_wake_word(heard, cfg.wake_words)
                if not request:
                    if request == "":
                        speaker.say("Yes?")
                        speaker.wait()
                        _cue()
                        request, asr_ms = listen(6)
                    if not request:
                        continue
            else:
                typed = console.input("\n[dim]⏎ talk / type › [/]").strip()
                speaker.stop()  # barge-in
                if typed:
                    request, asr_ms = typed, 0.0
                else:
                    _cue()
                    request, asr_ms = listen(8)
                    if not request:
                        console.print("[dim]  didn't catch that[/]")
                        continue
        except (EOFError, KeyboardInterrupt):
            break
        console.print(f"[bold]you ›[/] {request} [dim]({asr_ms:.0f} ms to transcribe)[/]")
        speaker.first_audio_at = None
        result = run_turn(agent, request, speaker, {"asr_ms": asr_ms, "mode": "voice"})
        if asr_ms and mic.last_end_time:
            speaker.wait(0.01)
            t_end = time.perf_counter() + 5
            while speaker.first_audio_at is None and time.perf_counter() < t_end and speaker.speaking:
                time.sleep(0.01)
            if speaker.first_audio_at:
                lat = (speaker.first_audio_at - mic.last_end_time) * 1000
                console.print(f"[dim]  end of speech → first audio: {lat:.0f} ms[/]")
                from onyx.app import write_trace

                write_trace("__latency__", result, {"voice_latency_ms": lat, "asr_ms": asr_ms, "mode": "voice-latency"})
        follow_up_until = time.perf_counter() + 8
    speaker.stop()


def cmd_undo(args) -> None:
    console.print(runtime.journal().undo_last())


def cmd_log(args) -> None:
    entries = runtime.journal().entries()[-args.n :]
    if not entries:
        console.print("[dim]No actions yet.[/]")
        return
    t = Table(title="Action log (newest last)", show_lines=False)
    for c in ("time", "status", "action", "undo"):
        t.add_column(c)
    for e in entries:
        st = {"done": "[green]done[/]", "declined": "[yellow]declined[/]", "blocked": "[red]blocked[/]", "failed": "[red]failed[/]"}.get(e["status"], e["status"])
        undo = "undone" if e.get("undone") else ("yes" if e.get("undo") else "")
        t.add_row(time.strftime("%d %b %H:%M", time.localtime(e["ts"])), st, (e.get("summary") or e["tool"])[:70], undo)
    console.print(t)


def cmd_memory(args) -> None:
    facts = runtime.memory().all()
    console.print("\n".join(f"{i}. {t}" for i, t in facts) if facts else "[dim]Nothing remembered yet.[/]")


def _pct(vals: list[float], p: float) -> float:
    if not vals:
        return float("nan")
    s = sorted(vals)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


def cmd_stats(args) -> None:
    from onyx.app import load_traces

    tr = load_traces()
    turns = [t for t in tr if t.get("request") != "__latency__"]
    if not turns:
        console.print("[dim]No traces yet. Use Onyx for a bit first.[/]")
        return
    ttft = [t["llm"][0]["ttft_ms"] for t in turns if t.get("llm")]
    total = [t["total_ms"] for t in turns]
    tps = [s["gen_tps"] for t in turns for s in t.get("llm", []) if s["gen_tps"] > 0]
    cached = sum(s["cached_tokens"] for t in turns for s in t.get("llm", []))
    prompt = sum(s["prompt_tokens"] for t in turns for s in t.get("llm", []))
    calls = [c for t in turns for c in t.get("calls", [])]
    voice = [t["voice_latency_ms"] for t in tr if "voice_latency_ms" in t]
    asr = [t["asr_ms"] for t in tr if t.get("asr_ms")]
    tbl = Table(title=f"Onyx performance · {len(turns)} requests")
    tbl.add_column("metric")
    tbl.add_column("p50", justify="right")
    tbl.add_column("p95", justify="right")
    tbl.add_row("first token (ms)", f"{_pct(ttft, 50):.0f}", f"{_pct(ttft, 95):.0f}")
    tbl.add_row("whole request (ms)", f"{_pct(total, 50):.0f}", f"{_pct(total, 95):.0f}")
    if asr:
        tbl.add_row("speech → text (ms)", f"{_pct(asr, 50):.0f}", f"{_pct(asr, 95):.0f}")
    if voice:
        tbl.add_row("end of speech → first audio (ms)", f"{_pct(voice, 50):.0f}", f"{_pct(voice, 95):.0f}")
    tbl.add_row("generation (tok/s)", f"{_pct(tps, 50):.0f}", f"{_pct(tps, 95):.0f}")
    console.print(tbl)
    ok = sum(1 for c in calls if c["ok"])
    console.print(
        f"KV-cache reuse: [bold]{cached / max(prompt, 1):.1%}[/] of prompt tokens · tool calls: {len(calls)} "
        f"({ok} ok, {sum(1 for c in calls if c['decision'] == 'declined')} declined, "
        f"{sum(1 for c in calls if c['decision'] == 'deny')} blocked)"
    )


def cmd_tools(args) -> None:
    from onyx.tools import load_all

    t = Table(title="Tools")
    for c in ("name", "risk", "reads outside text", "description"):
        t.add_column(c)
    for tool in load_all():
        t.add_row(tool.name, tool.risk.name, "yes" if tool.untrusted else "", tool.description[:80])
    console.print(t)


def cmd_doctor(args) -> None:
    from onyx.doctor import run_checks

    t = Table(title="Onyx doctor")
    t.add_column("")
    t.add_column("check")
    t.add_column("details / fix")
    for ok, name, detail in run_checks():
        t.add_row("[green]✓[/]" if ok else "[red]✗[/]", name, detail)
    console.print(t)


def cmd_learn(args) -> None:
    """Self-learning: practise, fine-tune on-device, keep the result only if it scores better."""
    import json as _json
    from pathlib import Path

    from onyx import settings
    from onyx.learn import pipeline

    latest = pipeline.learn_dir() / "latest.json"
    if args.compare:
        pipeline.compare(Path(args.compare).expanduser(), log=lambda m: print(m, flush=True))
        return
    if args.resume:
        run_dir = Path(args.resume).expanduser()
        part = _json.loads((run_dir / "partial.json").read_text())
        pipeline.finish(run_dir, part, adopt=not args.no_adopt, log=lambda m: print(m, flush=True))
        return
    if args.rollback:
        settings.save("adapter", "")
        console.print("Rolled back to the base model. Restart ONYX (onyx app) to apply.")
        return
    if args.status:
        if not latest.exists():
            console.print("[dim]No self-learning run yet. Start one with [bold]onyx learn[/] (about 30-40 minutes).[/]")
            return
        r = _json.loads(latest.read_text())
        b, a = r["before"], r["after"]
        t = Table(title=f"Self-learning run {r['started']} · {'ADOPTED' if r['adopted'] else 'not adopted'}")
        for col in ("", "before", "after"):
            t.add_column(col, justify="right")
        t.add_row("OnyxBench", f"{b['passed']}/{b['total']}", f"{a['passed']}/{a['total']}")
        t.add_row("OnyxBench-Hard (held out)", f"{b['hard_passed']}/{b['hard_total']}", f"{a['hard_passed']}/{a['hard_total']}")
        t.add_row("steps per task", f"{b['mean_steps']:.2f}", f"{a['mean_steps']:.2f}")
        t.add_row("tokens per task", f"{b['mean_tokens']:.0f}", f"{a['mean_tokens']:.0f}")
        t.add_row("grounding corrections", str(b["regrounded"]), str(a["regrounded"]))
        t.add_row("median request (ms)", f"{b['p50_ms']:.0f}", f"{a['p50_ms']:.0f}")
        console.print(t)
        console.print(f"Verdict: {r['verdict']} · dataset {r['dataset']} · training {r.get('training', {})}")
        return
    console.print("[bold]Self-learning[/]: practice, fine-tune on this Mac, keep the result only if it's better. "
                  "Quit the notch app first so there's memory for training.")
    pipeline.run(practice=args.practice, iters=args.iters, adopt=not args.no_adopt, log=lambda m: print(m, flush=True))


SAMPLE = "Hi, I'm Onyx. Your design review starts at 3 PM, and I've set a ten minute timer for the pasta."


def cmd_voices(args) -> None:
    """List, preview and choose ONYX's voice."""
    from onyx import settings
    from onyx.voice.neural_tts import DEFAULT_VOICE, VOICES
    from onyx.voice.tts import Speaker

    current = get_config().voice or DEFAULT_VOICE
    if args.name and args.set:
        if args.name not in VOICES:
            console.print(f"[red]Unknown voice {args.name}.[/] Choose one of: {', '.join(VOICES)}")
            return
        settings.save("voice", args.name)
        console.print(f"[green]ONYX will now speak as {VOICES[args.name].split(' ·')[0]}.[/] Restart the notch app with [bold]onyx app[/].")
        return
    names = [args.name] if args.name else list(VOICES)
    t = Table(title="ONYX voices (Kokoro-82M, on-device)")
    t.add_column("id")
    t.add_column("voice")
    for n in VOICES:
        t.add_row(("→ " if n == current else "  ") + n, VOICES[n])
    console.print(t)
    if not args.play:
        console.print("Preview: [bold]onyx voices --play[/] (or a single voice: [bold]onyx voices bf_emma --play[/]) · "
                      "Choose: [bold]onyx voices bf_emma --set[/]")
        return
    for n in names:
        console.print(f"[dim]Playing[/] {n}…")
        sp = Speaker(n)
        sp.say(SAMPLE)
        sp.wait(30)


def cmd_app(args) -> None:
    """Build (if needed) and launch the notch app."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    app = root / "build" / "Onyx.app"
    binary = app / "Contents" / "MacOS" / "Onyx"
    sources = list((root / "macos").rglob("*.swift")) + [root / "macos" / "Info.plist"]
    stale = not binary.exists() or any(s.stat().st_mtime > binary.stat().st_mtime for s in sources)
    if stale or args.rebuild:
        with console.status("Building the ONYX notch app…"):
            p = subprocess.run([str(root / "macos" / "build.sh")], capture_output=True, text=True)
        if p.returncode != 0:
            console.print(f"[red]Build failed:[/]\n{p.stdout}{p.stderr}")
            return
        console.print("[dim]Built build/Onyx.app (rebuilding means macOS asks for permissions again)[/]")
    subprocess.run(["pkill", "-f", "Onyx.app/Contents/MacOS/Onyx"], capture_output=True)
    subprocess.run(["open", str(app)], check=True)
    console.print("[green]ONYX is in your notch.[/] Click the notch, or say “Onyx, …”. "
                  "Quit with: [bold]open 'onyx://quit'[/]")


def cmd_bench(args) -> None:
    from onyx.bench.runner import main as bench_main

    bench_main(args)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="onyx", description="Onyx: a private voice agent that runs entirely on your Mac.")
    p.add_argument("--version", action="version", version=f"onyx {__version__}")
    sub = p.add_subparsers(dest="cmd")
    c = sub.add_parser("chat", help="type to Onyx (default)")
    c.add_argument("--speak", action="store_true", help="also speak replies")
    c.add_argument("--no-screen", action="store_true", help="don't keep a live view of the screen")
    v = sub.add_parser("voice", help="talk to Onyx")
    v.add_argument("--hands-free", action="store_true", help="always listening; start requests with the wake word")
    v.add_argument("--no-screen", action="store_true", help="don't keep a live view of the screen")
    a = sub.add_parser("ask", help="one request, then exit (good for hotkeys and Shortcuts)")
    a.add_argument("request", nargs="+")
    a.add_argument("--speak", action="store_true")
    a.add_argument("--attach", action="append", metavar="FILE", help="attach a PDF, image or document (repeatable)")
    ap = sub.add_parser("app", help="launch ONYX in the MacBook notch (builds the app the first time)")
    ap.add_argument("--rebuild", action="store_true")
    vo = sub.add_parser("voices", help="list, preview (--play) and choose (--set) ONYX's voice")
    vo.add_argument("name", nargs="?")
    vo.add_argument("--play", action="store_true")
    vo.add_argument("--set", action="store_true")
    le = sub.add_parser("learn", help="self-learning: practise, fine-tune on-device, adopt only if better")
    le.add_argument("--practice", type=int, default=120, help="number of practice tasks")
    le.add_argument("--iters", type=int, default=150, help="training steps")
    le.add_argument("--no-adopt", action="store_true", help="train and evaluate, but don't switch to the new adapter")
    le.add_argument("--status", action="store_true", help="show the last run's before/after numbers")
    le.add_argument("--rollback", action="store_true", help="go back to the base model")
    le.add_argument("--resume", metavar="RUN_DIR", help="finish an interrupted run (evaluate its adapter)")
    le.add_argument("--compare", metavar="RUN_DIR", help="greedy, noise-free comparison of the base model and a run's adapter")
    sub.add_parser("doctor", help="check models and macOS permissions")
    sub.add_parser("undo", help="undo the last change Onyx made")
    lg = sub.add_parser("log", help="show the action log")
    lg.add_argument("-n", type=int, default=20)
    sub.add_parser("memory", help="list remembered facts")
    sub.add_parser("stats", help="latency and reliability numbers from real use")
    sub.add_parser("tools", help="list tools and their risk levels")
    b = sub.add_parser("bench", help="run the task benchmark (safe: sandboxed and mocked)")
    b.add_argument("--only", help="comma-separated task ids")
    b.add_argument("--category", help="only this category")
    b.add_argument("--out", default="bench/results", help="where to write results")
    args = p.parse_args(argv)
    get_config()
    {
        None: cmd_chat, "chat": cmd_chat, "voice": cmd_voice, "ask": cmd_ask, "doctor": cmd_doctor, "undo": cmd_undo,
        "log": cmd_log, "memory": cmd_memory, "stats": cmd_stats, "tools": cmd_tools, "bench": cmd_bench, "app": cmd_app, "voices": cmd_voices, "learn": cmd_learn,
    }[args.cmd](args if args.cmd else argparse.Namespace(speak=False, no_screen=False))


if __name__ == "__main__":
    main()
