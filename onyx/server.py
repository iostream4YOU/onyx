"""Backend for the ONYX notch app.

The SwiftUI app in macos/ starts `python -m onyx.server` and talks to it with JSON
lines: commands on stdin, events on stdout. The engine is the same one the CLI uses.

Commands (app -> server)
  {"type": "ask", "text": "..."}                  typed request
  {"type": "listen"}                              mic button: listen now, no wake word needed
  {"type": "confirm_reply", "id": "...", "approve": true}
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
  confirm {id, what, why}  needs approval;  confirm_done {id, approve}
  answer {text, ms, steps, ttft}
  settings {...}           current toggles
  error {message}
"""

from __future__ import annotations

import json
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
        from onyx import settings

        self.learning = bool(settings.get("learning", False))  # keep successful requests to learn from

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

            self.set_state("starting", "Loading the model")
            self.agent = build_agent(self.confirm, self.cfg)
            self.set_state("starting", "Warming up")
            self.agent.warmup(cache_dir=self.cfg.data_dir / "cache")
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
        if self.speaker is None:
            from onyx.voice.tts import Speaker

            sp = Speaker(self.cfg.voice)
            sp._output = lambda a, sr, c: self.audio.play(a, sr, c) if self.audio.ready else sp.play_local(a, sr, c)
            self.speaker = sp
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

    def _janitor(self) -> None:
        """Unload speech recognition after 5 minutes without voice use, giving the memory back."""
        import gc

        while not self.quit.is_set():
            time.sleep(60)
            if self.asr is not None and not self.hands_free and not self.audio.ready and time.time() - self.last_voice > 300:
                with self._asr_lock:
                    self.asr = None
                gc.collect()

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
        elif t == "mic":
            self.audio.feed_mic(cmd.get("pcm", ""))
        elif t == "played":
            self.audio.on_played(int(cmd.get("id", 0)))
        elif t == "audio_ready":
            self.app_audio_failed = False
            # The app's mic is used either way (so it's released when the conversation ends). Without echo
            # cancellation ONYX would hear itself, so talking over it is disabled in that case.
            self.audio.aec = bool(cmd.get("aec"))
            self.audio.ready = True
            self.send("voice", status="duplex" if self.audio.aec else "push-to-talk", wake_words=self.cfg.wake_words)
        elif t == "audio_stopped":
            self.audio.ready = False
        elif t == "audio_failed":
            self.app_audio_failed = True
        elif t == "panel":
            self.panel_open = bool(cmd.get("open"))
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
            self.answer_confirm(str(cmd.get("id")), bool(cmd.get("approve")))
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
        elif t == "quit":
            self.quit.set()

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

                self.set_state("teaching" if skills_tools.is_recording() else "idle")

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
        self.send("request", text=text if text != "__undo__" else "Undo the last action", source=source)
        sp = self.ensure_speaker() if self.speak else None
        if self.speaker:
            self.speaker.stop()
        if text == "__undo__":
            msg = runtime.journal().undo_last()
            self.send("answer", text=msg, ms=0, steps=0, ttft=0)
            if sp:
                sp.say(msg)
            return

        self.set_state("thinking")

        def on_text(delta: str) -> None:
            self.send("delta", text=delta)
            if sp:
                sp.feed(delta)

        def on_event(kind: str, d: dict) -> None:
            if kind == "tool_start":
                self.send("tool", phase="start", name=d["name"], args=d["args"], risk=d["risk"])
            elif kind == "tool_end":
                self.send("tool", phase="end", name=d["name"], ok=d["ok"], ms=round(d["ms"]), decision=d["decision"],
                          output="" if d["ok"] else d["output"][:200])
            elif kind == "retract":
                if sp:
                    sp.stop()
                self.send("retract")

        result = self.agent.run(text, on_text=on_text, on_event=on_event, cancel=self.cancel)
        if result.cancelled:
            self.send("cancelled")
            return
        if sp:
            if result.streamed:
                sp.flush()
            elif result.text:
                sp.say(result.text)
        self.send("answer", text=result.text, ms=round(result.total_ms), steps=result.steps,
                  ttft=round(result.llm[0].ttft_ms) if result.llm else 0)
        write_trace(text, result, {"mode": f"notch-{source}"})
        if self.learning and self.agent._turns:  # keep clean successes to learn from (stays on this Mac)
            from onyx.learn.pipeline import record_real_turn

            record_real_turn(self.agent.system_messages() + self.agent._turns[-1]["messages"], result)
        if sp and sp.speaking:
            self.set_state("speaking")
            sp.wait(120)
        if source == "voice":
            self.follow_up_until = time.time() + 5  # a quick follow-up doesn't need another click

    # ------------------------------------------------------------------ approvals

    def confirm(self, what: str, why: str) -> bool:
        cid = uuid.uuid4().hex[:8]
        entry = {"ev": threading.Event(), "approve": False}
        self.confirms[cid] = entry
        self.send("confirm", id=cid, what=what, why=why)
        self.set_state("waiting")
        if self.speak:
            self.ensure_speaker().say(f"Should I {what}?")
        if self.source == "voice" and self.mic is not None and not self.audio.ready:
            threading.Thread(target=self._voice_confirm, args=(cid,), daemon=True).start()
        entry["ev"].wait(120)
        self.confirms.pop(cid, None)
        self.send("confirm_done", id=cid, approve=entry["approve"])
        self.set_state("thinking")
        return entry["approve"]

    def answer_confirm(self, cid: str, approve: bool) -> None:
        entry = self.confirms.get(cid)
        if entry and not entry["ev"].is_set():
            entry["approve"] = approve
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
                    time.sleep(0.2)  # waiting for a click (or for the app to start its audio)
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

        det = SpeechDetector()
        pre: collections.deque = collections.deque(maxlen=12)  # 360 ms of pre-roll
        frames: list = []
        capturing = engaged = False
        silence = 0
        votes: collections.deque = collections.deque(maxlen=9)
        silent_reads = 0
        session_start = time.time()
        while self.audio.ready and not self.quit.is_set():
            if (not self.hands_free and not capturing and not self._engaged() and time.time() - session_start > 1.5
                    and self.state in ("idle", "")):
                # Push-to-talk session is over: turn the mic off (the app stops its audio engine).
                self.audio.ready = False
                self.audio.drain()
                self.send("mic_off")
                return
            blk = self.audio.read(1.0)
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
            if self.listen_now.is_set() and not capturing and time.time() > self.follow_up_until:
                self.listen_now.clear()  # nobody spoke after the mic button: stop "listening"
                self.send("heard", text="")
                self.set_state("idle")
            speaking = bool(self.speaker and self.speaker.speaking)
            # Be stricter while ONYX talks: residual echo must not trigger a barge-in. Without echo
            # cancellation the mic hears ONYX's own voice, so speech during playback is ignored.
            speech = det.is_speech(blk, 0.65 if speaking else 0.5) and not (speaking and not self.audio.aec)
            votes.append(speech)
            if capturing or self.state == "listening":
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
            if silence * 30 >= 600 or len(frames) * 30 >= 15000:
                capturing = False
                pre.clear()
                votes.clear()
                self._handle_utterance(np.concatenate(frames), engaged, strip_wake_word)

    def _handle_utterance(self, audio, engaged: bool, strip_wake_word) -> None:
        if len(audio) < 16000 * 0.35:  # under 350 ms: a cough or a click
            if self.state == "listening" and not self.busy.is_set():
                self.set_state("idle")
            return
        self.set_state("transcribing") if engaged else None
        text, _ = self.asr.transcribe(audio)
        if not text:
            if engaged and not self.busy.is_set():
                self.set_state("idle")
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
        request = text if engaged else strip_wake_word(text, self.cfg.wake_words)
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
        self.requests.put((request, "voice"))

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
    os._exit(0)


if __name__ == "__main__":
    main()
