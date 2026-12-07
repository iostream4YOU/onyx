"""Backend for the ONYX notch app.

The SwiftUI app in macos/ starts `python -m onyx.server` and talks to it with JSON
lines: commands on stdin, events on stdout. The engine is the same one the CLI uses.

Commands (app -> server)
  {"type": "ask", "text": "..."}                  typed request
  {"type": "listen"}                              mic button: listen now, no wake word needed
  {"type": "confirm_reply", "id": "...", "approve": true, "args": {...}}   args: fields edited in the composer
  {"type": "hub"}                                 everything the Hub window shows (stats, history, settings)
  {"type": "set_dictation", "key": "polish"|"styles"|"dictionary"|"replacements", "value": ...}
  {"type": "set_pref", "key": "user_name"|"maps_app", "value": "..."}
  {"type": "connectors"}                          list connectors (Gmail, Apple Music, Maps, Messages)
  {"type": "set_connector", "id": "gmail", "value": bool}
  {"type": "stop"}                                stop speaking (barge-in)
  {"type": "undo"}
  {"type": "set", "key": "hands_free"|"speak"|"screen", "value": bool}
  {"type": "quit"}

Events (server -> app)
  status {state, detail}   state: starting|idle|listening|transcribing|thinking|waiting|speaking
  ready {name, model, tools, screen, hands_free, speak}
  wake                     the wake word was heard: pop the notch open
  level {rms}              mic level while listening, for the meter
  heard {text}             what speech recognition heard
  request {text, source}   a request started (source: typed|voice|button)
  delta {text}             streamed reply text
  retract                  the draft reply was withdrawn by the grounding check
  tool {phase, name, ...}  a tool call started or ended
  confirm {id, what, why, [tool, composer, args]}  needs approval (composer mail|message|whatsapp)
  confirm_done {id, approve}
  connectors {items: [{id, name, blurb, symbol, app, enabled, state, detail}]}
  answer {text, ms, steps, ttft}
  settings {...}           current toggles
  error {message}
"""

from __future__ import annotations

import json
from pathlib import Path
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid

YES = re.compile(r"\b(yes|yeah|yep|yup|sure|do it|go ahead|confirm|okay|ok|send it|please do|allow)\b", re.I)
NO = re.compile(r"\b(no|nope|don't|do not|stop|cancel|never mind|wait|deny)\b", re.I)
NAME = "ONYX"
DONE = re.compile(r"\b(done|finished|that's it|that is it|stop (recording|watching)|save (it|the skill))\b", re.I)


def protocol_stream():
    """Keep stdout for the protocol only: anything else that prints goes to stderr."""
    fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(fd, "w", buffering=1)


def chime(kind: str = "Tink") -> None:
    subprocess.Popen(["afplay", f"/System/Library/Sounds/{kind}.aiff"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Server:
    def __init__(self, out, cfg=None) -> None:
        from onyx.config import get_config

        self.out = out
        self.cfg = cfg or get_config()
        self._out_lock = threading.Lock()
        self.requests: queue.Queue[tuple] = queue.Queue()
        self.confirms: dict[str, dict] = {}
        self.busy = threading.Event()
        self.listen_now = threading.Event()
        self._audio_started = threading.Event()
        self.quit = threading.Event()
        from onyx import settings as _settings

        # Text-first: the always-listening wake word is opt-in. The mic otherwise runs only after a click.
        self.hands_free = (os.environ["ONYX_HANDS_FREE"] != "0") if "ONYX_HANDS_FREE" in os.environ \
            else bool(_settings.get("hands_free", False))
        self.speak = os.environ.get("ONYX_SPEAK", "1") != "0"
        self.follow_up_until = 0.0
        self.source = "typed"
        self.state = ""
        self.agent = None
        self.speaker = None
        self.mic = None
        self.asr = None
        self._last_level = 0.0
        from onyx.voice.bridge import AppAudio

        self.audio = AppAudio(self.send)  # echo-cancelled mic + playback through the app
        self.cancel = threading.Event()  # set when the user talks over a request in progress
        self.panel_open = False
        self.app_audio_failed = False
        self.last_voice = 0.0
        self._asr_lock = threading.Lock()
        self._speaker_lock = threading.Lock()
        self._last_warm = 0.0
        self.fast_ctx: dict = {}  # Context for instant follow-ups and explicit Music corrections.
        self._req_id = 0  # bumps with every request, so a stale spoken reply is dropped
        self.last_spoke = time.time()
        self._speaker_loading = threading.Event()
        from onyx import settings

        self.learning = bool(settings.get("learning", False))  # keep successful requests to learn from
        # Hold-to-talk: "command" while the talk key is held, "dictate" while the dictation key is held.
        self.ptt: str | None = None
        self.ptt_release = threading.Event()
        self.ptt_discard = False
        self._utt = 0  # id of the utterance being captured, so stale live captions are dropped
        self._wake_utt = -1  # utterance whose live caption already contained the wake word
        self._partial_busy = False
        self._transcribe_lock = threading.Lock()

    # ------------------------------------------------------------------ output

    def send(self, kind: str, **data) -> None:
        line = json.dumps({"type": kind, **data}, ensure_ascii=False, default=str)
        with self._out_lock:
            try:
                self.out.write(line + "\n")
                self.out.flush()
            except (BrokenPipeError, ValueError):
                self.quit.set()

    def set_state(self, state: str, detail: str = "") -> None:
        if state != self.state or detail:
            self.state = state
            self.send("status", state=state, detail=detail)

    def _level(self, rms: float) -> None:
        now = time.perf_counter()
        if now - self._last_level > 0.05:
            self._last_level = now
            self.send("level", rms=round(min(1.0, rms * 12), 3))

    # ------------------------------------------------------------------ startup

    def boot(self) -> None:
        try:
            from onyx.app import build_agent
            from onyx.voice.tts import Speaker

            self.set_state("starting", "Starting up")
            # The model loads when a request needs it (instant commands never do) and unloads when idle.
            self.agent = build_agent(self.confirm, self.cfg, lazy=True, on_model=lambda st: self.send("model", state=st),
                                     log=lambda msg: print(msg, file=sys.stderr, flush=True))
            self.agent.warmup(cache_dir=self.cfg.data_dir / "cache")
            from onyx.tools.alarms import ALARMS

            ALARMS.on_ring = self._alarm_ring
            ALARMS.on_change = lambda upcoming: self.send("alarms", alarms=upcoming)
            ALARMS.load()
            cache_dir = self.cfg.data_dir / "cache"
            if getattr(self.agent.llm, "loaded", True) is False and not any(cache_dir.glob("prefix-*.safetensors")):
                # First launch (or a new model): build the prompt cache once in the background, so later
                # loads take a second or two. The model unloads again when idle.
                threading.Thread(target=self.agent.llm.warm, daemon=True, name="onyx-first-prefill").start()
            _ = Speaker  # the neural voice loads on first use (see ensure_speaker), to keep memory free
            screen = self._start_screen()
            self.send("ready", name=NAME, model=self.cfg.model.split("/")[-1], tools=len(self.agent.tools),
                      screen=screen, hands_free=self.hands_free, speak=self.speak, learning=self.learning)
            self.set_state("idle")
            threading.Thread(target=self._worker, daemon=True, name="onyx-agent").start()
            threading.Thread(target=self._listener, daemon=True, name="onyx-listen").start()
            threading.Thread(target=self._janitor, daemon=True, name="onyx-janitor").start()
        except Exception as e:
            traceback.print_exc()
            self.send("error", message=f"Couldn't start: {e}")

    def ensure_speaker(self):
        """Load the neural voice the first time ONYX needs to speak."""
        with self._speaker_lock:
            if self.speaker is None:
                from onyx.voice.tts import Speaker

                sp = Speaker(self.cfg.voice)
                sp._output = lambda a, sr, c: self.audio.play(a, sr, c) if self.audio.ready else sp.play_local(a, sr, c)
                self.speaker = sp
        return self.speaker

    def speaker_soon(self, wait: float = 0.0):
        """The voice if it's loaded (or loads within `wait` seconds); starts loading it in the background
        otherwise, so a request never waits seconds for the voice before doing anything."""
        if self.speaker is not None:
            return self.speaker
        if not self._speaker_loading.is_set():
            self._speaker_loading.set()
            threading.Thread(target=self.ensure_speaker, daemon=True, name="onyx-voice-load").start()
        deadline = time.time() + wait
        while self.speaker is None and time.time() < deadline:
            time.sleep(0.05)
        return self.speaker

    def ensure_asr(self):
        """Load speech recognition the first time the mic is used (and again after it was unloaded)."""
        with self._asr_lock:
            if self.asr is None:
                from onyx.tools.apps import installed_apps
                from onyx.voice.asr import Transcriber

                apps = sorted({p.split("/")[-1].removesuffix(".app") for p in installed_apps().values()})
                self.asr = Transcriber(self.cfg.asr_model, extra_vocab=apps)
            if self.mic is None:
                from onyx.voice.mic import Mic

                self.mic = Mic()
        self.last_voice = time.time()
        return self.asr

    def _alarm_ring(self, alarm: dict) -> None:
        """An alarm went off: the notch shows it with Snooze and Stop while it rings."""
        from onyx.tools.alarms import ALARMS

        if self.speaker:
            self.speaker.stop()
        self.send("alarm", **alarm)

        def done() -> None:
            while ALARMS.ringing == alarm["id"]:
                time.sleep(0.5)
            self.send("alarm_done")
        threading.Thread(target=done, daemon=True).start()

    def maybe_prewarm(self, text: str, why: str) -> None:
        """Load the model while the user is still talking or typing, but only if the request so far
        isn't an instant command (those never need it)."""
        from onyx.agent import fastpath

        if len(text.split()) >= 3 and fastpath.parse(text, voice=True, context=self.fast_ctx) is None:
            self.prewarm(why)

    def prewarm(self, why: str = "") -> None:
        """The user is about to ask something: page the model back in while they speak or type."""
        if self.agent is None or self.busy.is_set() or time.time() - self._last_warm < 20:
            return
        self._last_warm = time.time()
        warm = getattr(self.agent.llm, "warm", None)
        if warm is None:
            return

        def run() -> None:
            try:
                ms = warm()
                if ms:
                    print(f"prewarm ({why}): {ms:.0f} ms", file=sys.stderr, flush=True)
            except Exception:
                traceback.print_exc()
        threading.Thread(target=run, daemon=True, name="onyx-prewarm").start()

    ASR_IDLE_S = 120    # speech recognition reloads in ~0.9 s (audio is buffered meanwhile)
    VOICE_IDLE_S = 600  # the neural voice takes ~2-3 s to reload, so it stays longer

    def _janitor(self) -> None:
        """Give memory back on an 8 GB Mac: unload speech recognition and the voice when they sit idle.
        Idle models get compressed by macOS anyway, which then slows everything down; unloading is cleaner."""
        while not self.quit.is_set():
            time.sleep(20)
            self._unload_idle(time.time())

    def _unload_idle(self, now: float) -> list[str]:
        import gc

        freed = []
        if (self.asr is not None and not self.hands_free and not self.audio.ready and self.ptt is None
                and now - self.last_voice > self.ASR_IDLE_S):
            with self._asr_lock:
                self.asr = None
            freed.append("speech recognition")
        sp = self.speaker
        if (sp is not None and not sp.speaking and not self.busy.is_set()
                and now - max(self.last_spoke, self.last_voice) > self.VOICE_IDLE_S):
            with self._speaker_lock:
                self.speaker = None
                self._speaker_loading.clear()
            freed.append("voice")
        if freed:
            gc.collect()
            print(f"janitor: unloaded {', '.join(freed)}", file=sys.stderr, flush=True)
        return freed

    def _start_screen(self) -> str:
        if not self.cfg.screen_watch:
            return "on demand"
        from onyx.vision.live import get_watcher

        try:
            get_watcher().start()
            return "live"
        except PermissionError:
            return "needs Screen Recording permission"
        except Exception as e:
            return f"off ({e})"

    # ------------------------------------------------------------------ commands

    def handle(self, cmd: dict) -> None:
        t = cmd.get("type")
        if t == "ask":
            text = str(cmd.get("text", "")).strip()
            files = [str(f) for f in cmd.get("attachments", []) if f]
            if text or files:
                self.requests.put((text or "Summarize the attached file.", "typed", files))
        elif t == "detach":
            from onyx import runtime

            name = str(cmd.get("name", ""))
            runtime.attachments().clear() if not name else runtime.attachments().remove(name)
            self.send("attachments", files=[d.summary() for d in runtime.attachments().docs.values()])
        elif t == "listen":
            if self.speaker:
                self.speaker.stop()
            self.listen_now.set()
            self.follow_up_until = time.time() + 6
            if self.audio.ready or self.app_audio_failed:
                self.set_state("listening")
            else:
                self.send("mic_restart")  # the app's audio isn't flowing: ask it to (re)start, then listen
        elif t in ("ptt_start", "dictate_start"):
            # A key is held: capture everything until it's released, no wake word or pause detection.
            if self.speaker:
                self.speaker.stop()
            if t == "ptt_start" and self.busy.is_set() and not self.confirms:
                self.cancel.set()  # talking over a request in progress replaces it
            self.ptt = "dictate" if t == "dictate_start" else "command"
            self.ptt_release.clear()
            self.ptt_discard = False
            self.listen_now.set()
            self.follow_up_until = time.time() + 120
            self.set_state("dictating" if self.ptt == "dictate" else "listening")
        elif t in ("ptt_end", "dictate_end"):
            if self.ptt is not None:
                self.ptt_release.set()
        elif t in ("alarm_stop", "alarm_snooze"):
            from onyx.tools.alarms import ALARMS

            if t == "alarm_stop":
                ALARMS.stop()
            else:
                ALARMS.snooze()
            self.send("alarm_done")
        elif t == "ptt_cancel":  # the key was part of a shortcut, or only tapped: discard what was captured
            if self.ptt is not None:
                self.ptt_discard = True
                self.ptt_release.set()
        elif t == "mic":
            if not self.ptt_release.is_set():
                self.audio.feed_mic(cmd.get("pcm", ""))
        elif t == "played":
            self.audio.on_played(int(cmd.get("id", 0)))
        elif t == "audio_ready":
            self.app_audio_failed = False
            # The app's mic is used either way (so it's released when the conversation ends). Without echo
            # cancellation ONYX would hear itself, so talking over it is disabled in that case.
            self.audio.aec = bool(cmd.get("aec"))
            self.audio.ready = True
            self._audio_started.set()
            self.send("voice", status="duplex" if self.audio.aec else "push-to-talk", wake_words=self.cfg.wake_words)
        elif t == "audio_stopped":
            self.audio.input_stopped()
        elif t == "audio_failed":
            self.app_audio_failed = True
        elif t == "panel":
            self.panel_open = bool(cmd.get("open"))
        elif t == "typing":  # what's in the panel's text field (debounced): warm the model if it'll be needed
            self.maybe_prewarm(str(cmd.get("text", "")), "typing")
        elif t == "teach_start":
            threading.Thread(target=self.teach_start, daemon=True).start()
        elif t == "teach_stop":
            threading.Thread(target=self.teach_stop, daemon=True).start()
        elif t == "reset":
            from onyx import runtime

            if self.agent:
                self.agent.reset()
            runtime.attachments().clear()
        elif t == "confirm_reply":
            self.answer_confirm(str(cmd.get("id")), bool(cmd.get("approve")), cmd.get("args"))
        elif t == "hub":
            threading.Thread(target=self.send_hub, daemon=True).start()
        elif t == "set_dictation":
            from onyx.voice import profile

            try:
                profile.save(str(cmd.get("key")), cmd.get("value"))
            except (KeyError, ValueError, TypeError) as e:
                self.send("error", message=f"Couldn't save that dictation setting: {e}")
            threading.Thread(target=self.send_hub, daemon=True).start()
        elif t == "set_pref":  # plain preferences from the Hub: your name, maps app
            from onyx import settings

            key, val = str(cmd.get("key")), cmd.get("value")
            if key in ("user_name", "maps_app") and isinstance(val, str):
                settings.save(key, val.strip())
            threading.Thread(target=self.send_hub, daemon=True).start()
        elif t == "connectors":
            threading.Thread(target=self.send_connectors, daemon=True).start()
        elif t == "set_connector":
            from onyx import connectors

            try:
                connectors.set_enabled(str(cmd.get("id")), bool(cmd.get("value")))
            except KeyError:
                self.send("error", message=f"Unknown connector {cmd.get('id')}")
            threading.Thread(target=self.send_connectors, daemon=True).start()
        elif t == "stop":
            if self.speaker:
                self.speaker.stop()
        elif t == "undo":
            self.requests.put(("__undo__", "button"))
        elif t == "set":
            key, val = cmd.get("key"), bool(cmd.get("value"))
            if key == "hands_free":
                from onyx import settings

                self.hands_free = val
                settings.save("hands_free", val)
            elif key == "speak":
                self.speak = val
                if not val and self.speaker:
                    self.speaker.stop()
            elif key == "learning":
                from onyx import settings

                self.learning = val
                settings.save("learning", val)
            elif key == "screen":
                from onyx import settings
                from onyx.vision.live import get_watcher

                settings.save("screen_live", val)
                try:
                    get_watcher().ensure_running() if val else get_watcher().stop()
                except Exception as e:
                    self.send("error", message=str(e))
            self.send_settings()
        elif t == "ax_dump" and os.environ.get("ONYX_DEV") == "1":  # development: an app's accessibility tree
            threading.Thread(target=self._ax_dump, args=(str(cmd.get("app", "")), str(cmd.get("out", ""))), daemon=True).start()
        elif t == "quit":
            self.quit.set()

    def _ax_dump(self, app: str, out: str) -> None:
        from onyx.tools.ui import _AS, _app_pid, _attr

        AS = _AS()
        pid, name = _app_pid(app)
        root = AS.AXUIElementCreateApplication(pid)
        win = _attr(root, "AXFocusedWindow") or ((_attr(root, "AXWindows") or [None])[0])
        lines: list[str] = []

        def walk(el, depth):
            if depth > 30 or len(lines) > 3000:
                return
            role = _attr(el, "AXRole") or ""
            bits = [f"{k}={str(_attr(el, k))[:60]!r}" for k in ("AXTitle", "AXDescription", "AXValue", "AXIdentifier", "AXSelected")
                    if _attr(el, k) not in (None, "", False)]
            acts = AS.AXUIElementCopyActionNames(el, None)
            lines.append("  " * depth + role + " " + " ".join(bits) + (f" actions={list(acts[1])}" if acts and acts[1] else ""))
            for k in _attr(el, "AXChildren") or []:
                walk(k, depth + 1)

        if win is not None:
            walk(win, 0)
        Path(out or "/tmp/onyx_ax.txt").write_text("\n".join(lines))
        print(f"ax_dump: {len(lines)} lines -> {out}", file=sys.stderr, flush=True)

    def send_settings(self) -> None:
        from onyx.vision.live import get_watcher

        self.send("settings", hands_free=self.hands_free, speak=self.speak, screen=get_watcher().running,
                  learning=self.learning)

    # ------------------------------------------------------------------ agent

    def _worker(self) -> None:
        while not self.quit.is_set():
            try:
                item = self.requests.get(timeout=0.5)
            except queue.Empty:
                continue
            text, source, files = (item + ([],))[:3] if len(item) == 2 else item
            self.busy.set()
            self.cancel.clear()
            try:
                if files:
                    self.ingest(files)
                self.run_request(text, source)
            except Exception as e:
                traceback.print_exc()
                self.send("error", message=str(e))
            finally:
                self.busy.clear()
                from onyx.tools import skills_tools

                if skills_tools.is_recording():
                    self.set_state("teaching")
                elif self.listen_now.is_set() and self.audio.ready:
                    self.set_state("listening", "follow-up")
                else:
                    self.set_state("idle")

    def ingest(self, files: list[str]) -> None:
        """Read attached files before answering; the app shows progress on each file's chip."""
        from onyx import runtime

        for f in files:
            name = f.rsplit("/", 1)[-1]
            self.set_state("reading", name)
            self.send("attachment", name=name, path=f, status="reading")
            try:
                doc = runtime.attachments().add(
                    f, progress=lambda i, n, name=name: self.send("attachment", name=name, path=f, status=f"page {i}/{n}"))
                self.send("attachment", name=name, path=f, status="ready", summary=doc.summary())
            except Exception as e:
                self.send("attachment", name=name, path=f, status="error", summary=str(e))

    def run_request(self, text: str, source: str) -> None:
        from onyx import runtime
        from onyx.app import write_trace

        self.source = source
        self._req_id += 1
        self.send("request", text=text if text != "__undo__" else "Undo the last action", source=source)
        # Only an already-loaded voice is used up front. Loading it (a few hundred MB) while the model
        # generates would make the two fight for memory on an 8 GB Mac; it loads after the answer instead.
        sp = self.speaker if self.speak else None
        if self.speaker:
            self.speaker.stop()
        if text == "__undo__":
            msg = runtime.journal().undo_last()
            self.send("answer", text=msg, ms=0, steps=0, ttft=0)
            if sp:
                sp.say(msg)
            return

        started: dict[str, dict] = {}

        def on_event(kind: str, d: dict) -> None:
            if kind == "tool_start":
                started[d["name"]] = d["args"]
                self.send("tool", phase="start", name=d["name"], args=d["args"], risk=d["risk"])
            elif kind == "tool_end":
                self.send("tool", phase="end", name=d["name"], ok=d["ok"], ms=round(d["ms"]), decision=d["decision"],
                          output="" if d["ok"] else d["output"][:200])
                if d["name"] == "look_at_screen" and self.state == "reading":
                    self.set_state("thinking")
                if d["name"] == "set_timer" and d["ok"]:  # the notch shows the countdown
                    a = started.get("set_timer", {})
                    secs = float(a.get("minutes", 0)) * 60
                    self.send("timer", label=str(a.get("label", "Timer")), seconds=round(secs), ends=time.time() + secs)
            elif kind == "retract":
                if sp:
                    sp.stop()
                self.send("retract")

        # Instant commands: no model, results in milliseconds.
        from onyx.agent import fastpath

        plan = (fastpath.parse(text, voice=source in ("voice", "ptt"), context=self.fast_ctx)
                if os.environ.get("ONYX_FAST", "1") != "0" else None)
        if plan is not None:
            self.set_state("working", plan.steps[0].say if plan.steps[0].say else "")
            self.send("plan", steps=[s.say for s in plan.steps], summary=plan.summary)
            try:
                result = self.agent.run_plan(text, plan, on_event=on_event)
            except fastpath.NotHandled:
                result = None
            if result is not None:
                ok = all(c.ok for c in result.calls)
                if ok and plan.context.get("setting"):
                    self.fast_ctx.update(setting=plan.context["setting"], steps=plan.context.get("steps"))
                last_call = result.calls[-1] if result.calls else None
                if last_call and last_call.name == "play_song":
                    query = last_call.args["query"]
                    playing = last_call.ok and last_call.output.startswith("Playing ")
                    original = plan.context.get("music_correction")
                    if playing and original and self.fast_ctx.get("music_failed"):
                        corrections = self.fast_ctx.setdefault("music_corrections", {})
                        if len(corrections) >= 32:
                            corrections.pop(next(iter(corrections)))
                        corrections[original.casefold()] = query
                    self.fast_ctx.update(music_query=query, music_failed=not playing)
                else:
                    self.fast_ctx.pop("music_query", None)
                self.send("answer", text=result.text, ms=round(result.total_ms), steps=0, ttft=0, fast=True, ok=ok)
                write_trace(text, result, {"mode": f"notch-{source}-fast"})
                if self.speak and result.text:
                    # Speak in the background: the next command shouldn't wait for this reply to finish
                    # (a new request cuts it off anyway), nor for the voice to load the first time.
                    self.last_spoke = time.time()
                    rid = self._req_id

                    def speak_later(reply: str = result.text) -> None:
                        sp = self.speaker_soon(wait=6)
                        if sp is not None and rid == self._req_id:  # nothing newer has started
                            sp.say(reply)
                    threading.Thread(target=speak_later, daemon=True, name="onyx-say").start()
                self._follow_up(source)
                return

        self.fast_ctx.pop("music_query", None)
        from onyx.agent.loop import screen_prefetch

        if screen_prefetch(text):
            self.set_state("reading", "your screen")
        else:
            self.set_state("thinking", "" if getattr(self.agent.llm, "loaded", True) else "Waking up the model…")

        def on_text(delta: str) -> None:
            self.send("delta", text=delta)
            if sp:
                sp.feed(delta)

        result = self.agent.run(text, on_text=on_text, on_event=on_event, cancel=self.cancel)
        if result.cancelled:
            self.send("cancelled")
            return
        if sp or self.speak:
            self.last_spoke = time.time()
        if sp:
            if result.streamed:
                sp.flush()
            elif result.text:
                sp.say(result.text)
        elif self.speak and result.text:  # the voice finished loading while the model worked
            sp = self.speaker_soon(wait=6)
            if sp:
                sp.say(result.text)
        self.send("answer", text=result.text, ms=round(result.total_ms), steps=result.steps,
                  ttft=round(result.llm[0].ttft_ms) if result.llm else 0,
                  ok=not any((not c.ok) and c.decision != "declined" for c in result.calls))
        write_trace(text, result, {"mode": f"notch-{source}"})
        mem = getattr(self.agent.llm, "memory", None)
        if mem:
            print(f"memory after request: {mem()} MB", file=sys.stderr, flush=True)
        if self.learning and self.agent._turns:  # keep clean successes to learn from (stays on this Mac)
            from onyx.learn.pipeline import record_real_turn

            record_real_turn(self.agent.system_messages() + self.agent._turns[-1]["messages"], result)
        if sp and sp.speaking:
            self.set_state("speaking")
            sp.wait(120)
        self._follow_up(source)

    def _follow_up(self, source: str) -> None:
        """After a spoken request, listen a few seconds more so a follow-up needs no click or wake word."""
        if source == "voice" and self.audio.ready:
            self.follow_up_until = time.time() + 6
            self.listen_now.set()

    # ------------------------------------------------------------------ approvals

    # Calls whose fields the notch shows in an editable composer (To / Subject / text) before they run.
    COMPOSERS = {"gmail_send": "mail", "gmail_draft": "mail", "gmail_reply": "mail", "send_text_message": "whatsapp",
                 "whatsapp_send": "whatsapp"}

    def send_connectors(self) -> None:
        from onyx import connectors

        self.send("connectors", items=connectors.listing())

    def confirm(self, what: str, why: str, tool: str = "", args: dict | None = None):
        cid = uuid.uuid4().hex[:8]
        entry = {"ev": threading.Event(), "approve": False, "args": None}
        self.confirms[cid] = entry
        extra = {}
        if tool in self.COMPOSERS and args:
            extra = {"tool": tool, "composer": self.COMPOSERS[tool],
                     "args": {k: v for k, v in args.items() if isinstance(v, str)}}
        self.send("confirm", id=cid, what=what, why=why, **extra)
        self.set_state("waiting")
        if self.speak:
            self.ensure_speaker().say(f"Should I {what}?")
        if self.source == "voice" and self.mic is not None and not self.audio.ready:
            threading.Thread(target=self._voice_confirm, args=(cid,), daemon=True).start()
        entry["ev"].wait(120)
        self.confirms.pop(cid, None)
        self.send("confirm_done", id=cid, approve=entry["approve"])
        self.set_state("thinking")
        if entry["approve"] and entry["args"]:
            return entry["args"]
        return entry["approve"]

    def answer_confirm(self, cid: str, approve: bool, args: dict | None = None) -> None:
        entry = self.confirms.get(cid)
        if entry and not entry["ev"].is_set():
            entry["approve"] = approve
            if approve and isinstance(args, dict):
                entry["args"] = {str(k): str(v) for k, v in args.items()}
            entry["ev"].set()

    def _voice_confirm(self, cid: str) -> None:
        if self.speaker:
            self.speaker.wait(10)
        entry = self.confirms.get(cid)
        if entry is None or entry["ev"].is_set():
            return
        chime()
        audio = self.mic.record(start_timeout=6, on_level=self._level,
                                stop_flag=lambda: cid not in self.confirms or self.confirms[cid]["ev"].is_set())
        if audio is None:
            return
        heard, _ = self.asr.transcribe(audio)
        self.send("heard", text=heard)
        if YES.search(heard) and not NO.search(heard):
            self.answer_confirm(cid, True)
        elif NO.search(heard):
            self.answer_confirm(cid, False)

    # ------------------------------------------------------------------ voice

    def _listener(self) -> None:
        """Voice entry point. The app's echo-cancelled audio (started only when you click the mic,
        or when the wake word is turned on) drives full duplex; the local mic is a fallback for when
        the app's audio engine isn't available."""
        from onyx.voice.asr import strip_wake_word

        self.send("voice", status="ready", wake_words=self.cfg.wake_words)
        while not self.quit.is_set():
            try:
                self._audio_started.clear()
                if self.audio.ready:
                    self.ensure_asr()
                    self._duplex()
                    continue
                if self.listen_now.is_set() and self.app_audio_failed:
                    self.listen_now.clear()
                    self.ensure_asr()
                    self._listen_for_command()
                    continue
                if not (self.hands_free and self.app_audio_failed):
                    self._audio_started.wait(0.2)  # start recognition as soon as mic audio is available
                    continue
                if self.busy.is_set() or (self.speaker and self.speaker.speaking):
                    time.sleep(0.1)
                    continue
                self.ensure_asr()
                audio = self.mic.record(
                    start_timeout=None,
                    stop_flag=lambda: self.listen_now.is_set() or self.busy.is_set() or not self.hands_free
                    or self.quit.is_set() or bool(self.speaker and self.speaker.speaking) or self.audio.ready,
                )
                if audio is None or self.audio.ready:
                    continue
                heard, _ = self.asr.transcribe(audio)
                request = None
                if heard:
                    request = heard if time.time() < self.follow_up_until else strip_wake_word(heard, self.cfg.wake_words)
                if request is None:
                    continue
                self.follow_up_until = 0.0
                self.send("wake")
                if request == "":
                    self._listen_for_command()
                else:
                    self.send("heard", text=request)
                    self.requests.put((request, "voice"))
            except Exception as e:
                traceback.print_exc()
                self.send("error", message=f"voice: {e}")
                time.sleep(1)

    # ------------------------------------------------------------------ full duplex

    def _engaged(self) -> bool:
        """True when speech is clearly meant for ONYX, so no wake word is needed."""
        return (bool(self.speaker and self.speaker.speaking) or self.busy.is_set() or self.listen_now.is_set()
                or bool(self.confirms) or time.time() < self.follow_up_until)

    def _duplex(self) -> None:
        """Always-on conversation loop over the app's echo-cancelled mic.

        Speech starts -> if ONYX is talking, it stops mid-sentence (barge-in); if it's
        still thinking, that request is dropped. Speech ends after a short pause -> the
        utterance is transcribed and handled. Needs a wake word only when idle."""
        import collections

        import numpy as np

        from onyx.voice.asr import strip_wake_word
        from onyx.voice.vad import SpeechDetector

        det = None  # Held keys supply both speech boundaries without a VAD pass.
        pre: collections.deque = collections.deque(maxlen=12)  # 360 ms of pre-roll
        frames: list = []
        capturing = engaged = False
        silence = 0
        votes: collections.deque = collections.deque(maxlen=9)
        silent_reads = 0
        last_partial = 0.0
        session_start = time.time()
        while self.audio.ready and not self.quit.is_set():
            if (not self.hands_free and not capturing and not self._engaged() and time.time() - session_start > 1.5
                    and self.state in ("idle", "")):
                # Push-to-talk session is over: turn the mic off (the app stops its audio engine).
                self.audio.ready = False
                self.audio.drain()
                self.send("mic_off")
                return
            blk = self.audio.read(0.1 if capturing and self.ptt else 1.0)
            if blk is None and self.ptt is not None and (capturing or self.ptt_release.is_set()):
                blk = np.empty(0, dtype=np.float32)
            if blk is None:
                silent_reads += 1
                if silent_reads >= 4:  # no audio from the app for 4 s: release its mic, use the local one
                    self.audio.ready = False
                    self.app_audio_failed = True
                    self.send("mic_off")
                    self.send("error", message="ONYX's microphone engine stopped delivering audio; switched to the basic mic.")
                    if self.state in ("listening", "transcribing"):
                        self.set_state("idle")
                    return
                if self.listen_now.is_set() and time.time() > self.follow_up_until:
                    self.listen_now.clear()
                    self.send("heard", text="")
                    self.set_state("idle")
                continue
            silent_reads = 0
            if self.ptt and not capturing:
                # Key held: start capturing at once (with the pre-roll), no voice-activity vote needed.
                capturing, frames, silence, engaged = True, list(pre), 0, True
                self._utt += 1
                last_partial = time.time()
            if self.listen_now.is_set() and not capturing and time.time() > self.follow_up_until:
                self.listen_now.clear()  # nobody spoke after the mic button: stop "listening"
                self.send("heard", text="")
                self.set_state("idle")
            speaking = bool(self.speaker and self.speaker.speaking)
            # Be stricter while ONYX talks: residual echo must not trigger a barge-in. Without echo
            # cancellation the mic hears ONYX's own voice, so speech during playback is ignored.
            held = self.ptt is not None
            if held:
                speech = True
            else:
                if det is None:
                    det = SpeechDetector()
                speech = det.is_speech(blk, 0.65 if speaking else 0.5) and not (speaking and not self.audio.aec)
                votes.append(speech)
            if blk.size and (capturing or self.state == "listening"):
                self._level(float(np.sqrt(np.mean(np.square(blk)))))
            if not capturing:
                pre.append(blk)
                if self.listen_now.is_set() and self.state != "listening":
                    self.set_state("listening")
                # Sliding vote: speech has short dips between syllables, so count recent windows.
                recent = list(votes)
                started = sum(recent[-9:]) >= 6 if speaking else sum(recent[-5:]) >= 3
                if started:
                    capturing, frames, silence = True, list(pre), 0
                    engaged = self._engaged()
                    self._utt += 1
                    last_partial = time.time()
                    if speaking:
                        self.speaker.stop()
                        self.send("barge_in", during="speaking")
                    if self.busy.is_set() and not self.confirms:
                        self.cancel.set()  # talking over a request in progress drops it
                        self.send("barge_in", during="thinking")
                    if engaged:
                        self.set_state("listening")
                continue
            frames.append(blk)
            silence = 0 if speech else silence + 1
            if not engaged and self._wake_utt == self._utt:
                engaged = True  # the live caption already heard "Onyx": treat the rest as a request
            done = self.ptt_release.is_set() if held else silence * 30 >= 600
            if done or len(frames) * 30 >= (60000 if held else 15000):
                capturing = False
                pre.clear()
                votes.clear()
                mode = self.ptt
                self._utt += 1  # any caption still being computed is now stale
                if held:
                    discard = self.ptt_discard
                    if self.ptt_release.is_set() and not discard:
                        frames.extend(self.audio.take_pending_input())
                    self._end_ptt(keep_state=not discard)
                    if discard:
                        continue
                self._handle_utterance(np.concatenate(frames), engaged, strip_wake_word, mode=mode)
                continue
            # An endpoint needs only the final transcript. A simultaneous caption would
            # decode the same audio and compete for the recognizer lock.
            now = time.time()
            if (engaged or self.hands_free) and not self._partial_busy and now - last_partial >= self._partial_every() \
                    and len(frames) * 30 >= 450:
                last_partial = now
                self._partial_busy = True
                threading.Thread(target=self._partial, args=(np.concatenate(frames), self._utt, engaged),
                                 daemon=True).start()

    def _partial_every(self) -> float:
        return 0.3 if getattr(self.asr, "backend", "") == "parakeet" else 0.9

    def _partial(self, audio, utt: int, engaged: bool) -> None:
        """Live caption for the utterance in progress (runs beside the capture loop)."""
        from onyx.voice.asr import strip_wake_word

        try:
            with self._transcribe_lock:
                if utt != self._utt:
                    return
                text, _ = self.asr.transcribe(audio)
            if utt != self._utt or not text:
                return
            if not engaged:
                rest = strip_wake_word(text, self.cfg.wake_words)
                if rest is None:
                    return  # not addressed to ONYX: show nothing
                if self._wake_utt != utt:
                    self._wake_utt = utt
                    self.send("wake")
                    self.set_state("listening")
                text = rest
            elif self.ptt != "dictate":
                rest = strip_wake_word(text, self.cfg.wake_words)
                text = rest if rest else text
            if text:
                self.send("partial", text=text)
                if self.ptt != "dictate":
                    self.maybe_prewarm(text, "speech")
        except Exception:
            traceback.print_exc()
        finally:
            self._partial_busy = False

    def _end_ptt(self, keep_state: bool = False) -> None:
        self.ptt = None
        self.ptt_discard = False
        self.ptt_release.clear()
        self.listen_now.clear()
        self.follow_up_until = 0.0
        if not self.hands_free and self.audio.ready:
            # The utterance is already in frames. Release the input before ASR,
            # tool execution, confirmations and playback can keep the session alive.
            self.audio.ready = False
            self.audio.drain()
            self.send("mic_off", source="ptt")
        if not keep_state and not self.busy.is_set():
            self.send("heard", text="")
            self.set_state("idle")

    def _handle_utterance(self, audio, engaged: bool, strip_wake_word, mode: str | None = None) -> None:
        if len(audio) < 16000 * (0.25 if mode else 0.35):  # a cough or a click
            if self.state in ("listening", "dictating") and not self.busy.is_set():
                self.set_state("idle")
            return
        self.set_state("transcribing") if engaged else None
        with self._transcribe_lock:
            text, _ = self.asr.transcribe(audio)
            if mode == "command" and not self.confirms:
                from onyx.agent.fastpath import parse
                from onyx.voice.asr import has_speech, quiet_speech_retry

                if text:
                    if parse(text, voice=True, context=self.fast_ctx) is None and not has_speech(audio):
                        text = ""
                else:
                    retry = quiet_speech_retry(audio)
                    if retry is not None:
                        text, _ = self.asr.transcribe(retry)
                        # A noisy second pass should not start an open-ended request.
                        if text and parse(text, voice=True, context=self.fast_ctx) is None:
                            text = ""
        if not text:
            if engaged and not self.busy.is_set():
                self.set_state("idle")
            return
        if mode == "dictate":
            self._dictate(text)
            return
        from onyx.tools import skills_tools

        if skills_tools.is_recording():  # "Onyx, done" ends a teach session
            said = strip_wake_word(text, self.cfg.wake_words)
            if said is not None and (said == "" or DONE.search(said)):
                self.teach_stop()
            return
        if self.confirms:  # answering an approval out loud
            cid = next(iter(self.confirms))
            self.send("heard", text=text)
            if YES.search(text) and not NO.search(text):
                self.answer_confirm(cid, True)
            elif NO.search(text):
                self.answer_confirm(cid, False)
            return
        if not engaged and not self.hands_free:
            return  # the mic is only for the conversation you started; no wake word listening
        stripped = strip_wake_word(text, self.cfg.wake_words)
        request = (stripped if stripped else text) if engaged else stripped
        if request is None:
            return  # not meant for ONYX
        self.listen_now.clear()
        self.follow_up_until = 0.0
        if request == "":  # just "Onyx": open up and listen for the request
            self.send("wake")
            self.listen_now.set()
            self.follow_up_until = time.time() + 6
            self.set_state("listening")
            chime()
            return
        if not engaged:
            self.send("wake")
        self.send("heard", text=request)
        self.requests.put((request, "ptt" if mode == "command" else "voice"))

    def _dictate(self, raw: str) -> None:
        from onyx.mac.osa import front_window_title, frontmost_app
        from onyx.voice import profile
        from onyx.voice.dictation import insert

        t0 = time.perf_counter()
        app = frontmost_app()
        llm = getattr(getattr(self, "agent", None), "llm", None)
        result = profile.process(raw, app, front_window_title(), polisher=profile.llm_polisher(llm) if getattr(llm, "loaded", False) else None)
        text = result["text"]
        ok = True
        try:
            insert(text)
            self.send("dictation", text=text, ok=True, style=result["style"])
        except Exception as e:
            ok = False
            self.send("dictation", text=text, ok=False, error=str(e))
        try:
            profile.log(raw, result, app, ok, (time.perf_counter() - t0) * 1000)
        except OSError:
            pass
        self.set_state("idle")

    # ------------------------------------------------------------------ the Hub window

    def send_hub(self) -> None:
        from onyx import connectors, settings
        from onyx.agent.fastpath import first_name as _first_name
        from onyx.hub import overview
        from onyx.voice import profile

        self.send("hub", **overview(), dictation=profile.load(), connectors=connectors.listing(),
                  user_name=settings.get("user_name", "") or _first_name(), maps_app=settings.get("maps_app", "Apple Maps"),
                  browser=settings.get("browser", "Brave Browser"))

    # ------------------------------------------------------------------ teach mode

    def teach_start(self, name: str = "") -> None:
        from onyx.tools import skills_tools

        try:
            skills_tools.start_recording(name, on_step=lambda steps: self.send("teach", steps=len(steps)))
        except PermissionError as e:
            self.send("error", message=str(e))
            return
        self.send("teach", steps=0)
        self.set_state("teaching")
        if self.speak:
            self.ensure_speaker().say("Watching. Do it once, then say Onyx, done.")

    def teach_stop(self) -> None:
        from onyx.teach.skills import describe, slug
        from onyx.tools import skills_tools

        rec = skills_tools._session.get("recorder")
        raw = list(rec.steps) if rec else []
        apps = [s["app"] for s in raw if s.get("app")]
        labels = [s["label"] for s in raw if s.get("action") == "click" and s.get("label")]
        guess = " ".join(([apps[0]] if apps else []) + labels[-2:]) or "my task"
        skill = skills_tools.stop_recording(skills_tools._session.get("name") or guess)
        self.send("request", text="Save what I just did as a skill", source="button")
        if skill is None or not skill.steps:
            msg = "I didn't see any steps I could repeat, so I didn't save a skill."
        else:
            params = f" Fill-in parts: {', '.join(skill.params)}." if skill.params else ""
            msg = (f"Learned “{skill.name}” with {len(skill.steps)} steps.{params} "
                   f"Say “Onyx, run {skill.name.replace('_', ' ')}” any time.\n\n{describe(skill)}")
        self.send("answer", text=msg, ms=0, steps=0, ttft=0)
        self.set_state("idle")
        if self.speak:
            self.ensure_speaker().say(msg.split("\n")[0])
        _ = slug

    def _listen_for_command(self) -> None:
        self.set_state("listening")
        chime()
        audio = self.mic.record(start_timeout=6, on_level=self._level)
        if audio is None:
            self.send("heard", text="")
            self.set_state("idle")
            return
        self.set_state("transcribing")
        text, _ = self.asr.transcribe(audio)
        self.send("heard", text=text)
        if text:
            self.requests.put((text, "voice"))
        else:
            self.set_state("idle")


def main() -> None:
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    out = protocol_stream()
    server = Server(out)
    threading.Thread(target=server.boot, daemon=True, name="onyx-boot").start()

    def read_commands() -> None:
        for line in sys.stdin:  # the app closing stdin means it quit
            line = line.strip()
            if not line:
                continue
            try:
                server.handle(json.loads(line))
            except json.JSONDecodeError:
                server.send("error", message="bad command")
            if server.quit.is_set():
                break
        server.quit.set()

    threading.Thread(target=read_commands, daemon=True, name="onyx-stdin").start()
    # The main thread runs the Cocoa run loop. macOS delivers app launches and quits, the frontmost
    # app and other workspace changes through it: without it NSWorkspace's lists are a snapshot
    # from startup, and "pause the music" or "quit Calculator" would think those apps aren't running.
    from Foundation import NSDate, NSRunLoop

    while not server.quit.is_set():
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.25))
    os._exit(0)


if __name__ == "__main__":
    main()
