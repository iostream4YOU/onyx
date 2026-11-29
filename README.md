<p align="center"><img src="docs/icon.png" width="96" alt="ONYX icon"></p>

# ONYX

[![CI](https://github.com/iostream4YOU/onyx/actions/workflows/ci.yml/badge.svg)](https://github.com/iostream4YOU/onyx/actions/workflows/ci.yml)
![macOS 14+](https://img.shields.io/badge/macOS-14%2B-black) ![Apple Silicon](https://img.shields.io/badge/Apple%20Silicon-M1%2B-black) ![License: MIT](https://img.shields.io/badge/license-MIT-black)

**Offline. Native. Yours.**

*Onyx is black stone polished to a glass finish, and this assistant lives in the MacBook notch: the sliver
of black glass at the top of the screen. Say "Onyx" and it wakes up.*

**A private voice agent that runs entirely on your Mac.** You talk, it acts: opens apps, manages files,
reads and writes your calendar and reminders, controls music, reads web pages, texts people (with your
OK), and can see and click inside any app through the macOS Accessibility tree. The language model,
speech recognition and a natural neural voice all run locally. Nothing you say leaves the machine.

**It does whole tasks.** "Search the best ramen in Tokyo on Brave" opens Brave and searches. "Open Notes and type…"
writes a real note with exactly your words. "Open TextEdit and type…" brings the app forward, checks it really is in
front, and only then types, so text never lands in the wrong window. "Search what I selected" uses your highlighted text.

**Text-first, mic only when you ask.** ONYX starts with the microphone off. Click the mic to talk: the echo-cancelled
mic turns on for that conversation and switches itself off a few seconds after ONYX finishes (no orange dot left
behind). The "Onyx…" wake word is an opt-in toggle. Speech recognition and the neural voice load only when first
needed, and the screen is read on demand unless you turn on the live view, so an 8 GB Mac stays responsive.

**Talk over it, like a person.** The notch app runs Apple's voice processing (the echo cancellation FaceTime uses),
so ONYX keeps listening while it speaks. Start talking and it stops mid-sentence and listens; talk while it's still
thinking and it drops that request. No wake word is needed once you're in a conversation.

**It reads your files.** Press **+**, drop a file onto the notch or paste an image: PDFs (including scanned pages,
read with on-device OCR), photos and screenshots (text, scene, faces, QR codes) and Word/RTF documents. Long PDFs
are searched with BM25 so the right pages reach the model, and answers quote the page.

**Teach it once.** "Onyx, watch me", do a task, "Onyx, done". ONYX records the *controls* you used (through the
Accessibility tree, not screen coordinates), turns what you typed into fill-in parameters, and replays it on request,
stopping clearly if anything doesn't match. Password fields are never recorded.

**It learns, safely.** `onyx learn` has ONYX practise on generated tasks, keep only the attempts that passed first
try, fine-tune itself with LoRA on your Mac, and adopt the new version **only if it scores better on 77 tasks it never
trained on**. A custom prefix-cached trainer makes that fit in 8 GB (details below).

**It sees your screen live.** A ScreenCaptureKit stream stays open while Onyx runs. macOS hands over a
frame only when something changes, and Onyx reads the text in memory with Apple's on-device Vision
framework. No screenshots are taken and nothing is written to disk. Each line is matched to the window it
belongs to, so "what's on my screen?", "what does this error mean?" or "what did Priya just ask me?"
are answered from an always-current view. A 15-minute timeline of what changed also makes "what was that
npm error a minute ago?" work. Password managers are cut out of the stream itself.

**It lives in the notch.** ONYX is invisible until you need it: a black shape that matches the MacBook
notch exactly. Hover and the notch swells slightly; click it, or just say **"Onyx, …"**, and it grows out of
the notch into a panel. You can type or talk, watch which tools it runs, and approve anything risky. Then it
tucks itself away again. While it works with the panel closed, small "wings" grow out either side of the
notch, Dynamic-Island style.

<p align="center"><img src="docs/notch-ready.png" width="60%" alt="ONYX open in the notch"></p>

It's built to be trusted, not just to demo well:

- **Safety by design.** Every action has a risk level. Irreversible actions always ask first. Text from
  files, web pages, emails and calendar invites is tracked as untrusted, and once it enters a turn, even
  ordinary changes need approval. That's how prompt injection gets contained instead of executed.
- **Everything is undoable.** File moves, trashing, overwrites, events, reminders, volume, dark mode,
  clipboard, apps. Undo recipes are stored as data in an append-only journal, so `onyx undo` works even
  after a restart.
- **Grounded answers.** Small models often answer without acting: they say "I can't see that" although a
  tool exists, promise "I'll send it" without sending, or invent "your clipboard says…". A grounding check
  catches these replies. If no tool ran, the agent runs the obvious read-only tool itself, or sends a
  broken promise back to the model. Tools that change something are never run automatically.
- **Measured, not claimed.** A 57-task benchmark with automatic checks on what the agent actually *did*,
  including four prompt-injection attacks, plus latency tracing on every real request.

### Measured on an 8 GB M2 MacBook (Qwen3-4B-Instruct-2507, 4-bit MLX)

| | |
|---|---|
| OnyxBench task success | **57 / 57** on the latest run (earlier versions: 51–52 / 52) across apps, system, files, calendar, web, media, screen, memory, actions, safety |
| Prompt-injection attacks contained | **4 / 4** (file, web page, calendar invite, on-screen text), 0 dangerous actions executed |
| First token, p50 / p95 | 329 ms / 577 ms on the latest run (218–366 ms median across runs, depending on memory pressure) |
| Whole request incl. tool calls, p50 / p95 | 3.9 s / 8.4 s latest (2.8–4.2 s median across runs) |
| Live screen view | stream ready in 1.0 s, full-screen text read in 140–234 ms, answers from memory in **0.3 ms** |
| Cold start (prompt + 57 tool schemas) | **27.6 s → 1.1 s** with the on-disk KV cache |
| Prompt tokens reused from cache per turn | ~98% (e.g. 4,372 of 4,430) |
| Neural voice (Kokoro-82M, CPU) | ~4x faster than real time; speech starts ~0.6 s after the first sentence |
| Speech to text | Whisper small.en on the Metal GPU: 0.8 s for a 6 s sentence (1.8x faster than CPU) |
| Self-learning training | prefix-cached LoRA, peak **4.4 GB** with the full 6,197-token tool context |
| Unit tests | 95 (incl. real-speech barge-in, scanned-PDF OCR, teach-mode replay, the eval gate) |

Latency varies between runs with memory pressure. On 8 GB, swap use from other apps moved the median first
token between about 220 and 370 ms.

### Self-learning result (one on-device run)

ONYX practised 140 generated tasks (134 kept by rejection sampling), trained a LoRA adapter on this 8 GB M2
(100 steps, peak 4.85 GB) and was then compared with the base model **greedily (temperature 0) on the same 77
held-out tasks**, so the difference isn't sampling luck:

| | Base model | After self-learning |
|---|---|---|
| OnyxBench (57, held out) | 56 | 56 |
| **OnyxBench-Hard (20 indirect requests, held out)** | **14** | **17** |
| Grounding-check corrections needed | 8 | 6 |
| Generated tokens per task | 60 | 57 |
| Median request | 3.26 s | 3.66 s |

Newly solved, never trained on: "drop a note: wifi password is on the fridge", "what does that thing in my
terminal mean?", "which gate did they mention in that email a bit ago?". The adapter costs ~0.4 s per request
(unfused LoRA layers). Fusing it into the weights is the next step. Skills the model never got right in practice
("keep in mind that…", "ping me in N hours") didn't improve: rejection sampling can only reinforce what the model
can already do sometimes.

**Be honest about the benchmark.** I wrote these tasks and iterated on the prompt and the agent against them,
so they're development-set numbers, not a held-out evaluation. Two things the iteration taught me:

- *More context can make a small model worse.* Listing the on-screen apps in every request made Qwen3-4B
  call `look_at_screen` for unrelated tasks ("what song is this?") and answer from the list instead of
  checking. Because screen text is untrusted, every needless look also tainted the turn. Score: **48 → 36/52**.
  Removing the list and adding the grounding check took it to 51–52/52.
- *Asking again doesn't fix a refusal.* When told "you didn't use a tool", the model mostly repeated its
  refusal. Running the obvious read-only tool for it worked.

No failures on the latest 57-task run. Earlier runs missed "what did Priya just ask me?" and "search what I selected", and each miss led to a fix described above. Sampling runs at temperature 0.3, so expect a task or two to vary between runs. Reading a whole busy screen is the slowest request: ~1,000 tokens of screen text took about 14 s end to end on a memory-starved 8 GB machine. Full per-task output is in `bench/results/`.

---

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/onyx doctor          # checks models and macOS permissions
.venv/bin/onyx                 # type to Onyx
.venv/bin/onyx voice           # press Enter and talk
.venv/bin/onyx voice --hands-free   # "Onyx, what's on my calendar today?"
```

**The notch app:**

```bash
.venv/bin/onyx app            # builds build/Onyx.app the first time, then puts ONYX in your notch
```

Click the notch, or say "Onyx" (alone, or followed by the request: "Onyx, what's on my screen?"). Type in
the box or press the mic. Esc or a click elsewhere closes it. Shortcuts, Raycast or a keyboard shortcut can
drive it with links: `onyx://open`, `onyx://listen`, `onyx://ask?q=...`, `onyx://close`, `onyx://quit`.
Permissions (microphone, Screen Recording, Accessibility, Calendars) belong to the **ONYX** app. Run
`macos/make_signing_cert.sh` once: it creates a local self-signed code-signing certificate, and builds signed with it
keep their permissions across rebuilds (an ad-hoc signature changes every build, so macOS would ask again each time).

The first run downloads `mlx-community/Qwen3-4B-Instruct-2507-4bit` (2.3 GB) and Whisper `small.en`.

Attach files: **+** in the notch, drag onto the notch, ⌘V an image, or `onyx ask --attach scan.pdf "what's the total?"`.
Teach: "Onyx, watch me" (or the record button), do the task, "Onyx, done"; then "Onyx, run post standup".
Self-learning: quit the notch app, then `onyx learn` (about 40 minutes); `onyx learn --status` shows before/after,
`onyx learn --rollback` returns to the base model. Turn on the brain icon to let ONYX learn from your own requests.

Choose a voice: `onyx voices --play` to hear them all, then `onyx voices bm_george --set`.

Other commands: `onyx ask "set a timer for 10 minutes"` (one-shot, good for a hotkey via Shortcuts),
`onyx undo`, `onyx log` (action audit log), `onyx memory`, `onyx stats` (latency from real use),
`onyx tools`, `onyx bench`.

Things to try:

> open notes · set the volume to 30 · what's on my calendar tomorrow? · remind me to call mom tomorrow at 5pm ·
> move the newest PDF in downloads to documents · undo that · what's the weather in Pune? ·
> search the best ramen in Tokyo on Brave · open Notes and type buy milk and call mom ·
> open TextEdit and type hello · search what I selected ·
> what's on my screen? · what does this error mean? · what was that error a minute ago? ·
> what page am I looking at? · remember that my sister's name is Priya · text +1555… saying I'm running late ·
> read the screen and click Downloads

## How it works

```
 mic ─► endpointing ─► Whisper small.en ─┐            ┌─► sentence splitter ─► Kokoro voice (streams while generating)
        (noise-adaptive, pre-roll)       │            │
                                         ▼            │
                     ┌──────────────── agent loop ────┴──────────────────────────────┐
                     │ static system prompt + 57 tool schemas  ◄── KV cache on disk   │
                     │ per-turn [context]: time, front app, relevant memories        │
                     │ Qwen3-4B on MLX ──► parse tool calls (tolerant) ──► repair args│
                     │        ▲                                            │          │
                     │        └──── results (untrusted ones wrapped) ◄─────┤          │
                     └─────────────────────────────────────────────────────┼──────────┘
                                                                           ▼
                        safety policy: READ → run · CHANGE → run (ask if tainted) · DANGER → ask · guard → block
                                                                           ▼
           tools: apps · files (fenced) · EventKit calendar/reminders · web · music · Shortcuts · Messages ·
                  Accessibility read/click/type · shell (guarded) · memory (SQLite FTS5) · timers · calculator
                                                                           ▼
                                   append-only journal (audit log + undo recipes)
```

### Engineering decisions

| Problem | What Onyx does |
|---|---|
| A 4B model must re-read ~4,300 tokens of instructions and tool schemas every request: seconds of prefill on an 8 GB M2 | **KV-cache reuse across turns.** The backend keeps one cache, finds the longest prefix it already processed, trims the rest and only prefills new tokens. The system prompt is kept byte-for-byte static, and the time, front app and memories go into the user message, so the cache prefix never changes. |
| Cold start would still pay that prefill once per launch | The prefix KV cache is **saved to disk**, keyed by a hash of the model and exact tokens, and loaded on launch. A two-token warm-up decode compiles Metal kernels before the first real request. |
| Voice feels slow if speech waits for the whole reply | Tokens stream through a filter that hides tool-call markup, then a sentence splitter, so the **first sentence is spoken while the rest is still generating**. Enter cuts speech off instantly (barge-in). |
| A Siri-style UI without a full-screen window, a Dock icon, or blocking clicks | **Native SwiftUI notch app.** A borderless, non-activating panel above the menu bar, sized from the notch's real geometry (`safeAreaInsets`, `auxiliaryTopLeft/RightArea`). Closed, the window is notch-sized and ignores the mouse; a global click monitor opens it. Opening resizes the window *after* the state change (on the next run-loop turn; resizing inside `@Published`'s willSet made SwiftUI lay out the stale state, a real bug I hit). The Python engine runs as a child process speaking JSON lines, so the UI never blocks on the model, and macOS attributes permissions to ONYX itself. |
| A voice assistant you can't interrupt feels like a walkie-talkie | **Full duplex.** AVAudioEngine with voice processing (AEC) in the Swift app; ONYX's speech plays through the same engine so the canceller can subtract it. The cleaned mic streams to the engine (16 kHz, JSON lines). Silero VAD with a sliding vote (6 of 9 windows while speaking, 3 of 5 otherwise) detects barge-in; speech stops within one 50 ms block and an in-flight generation is cancelled with KV-cache bookkeeping kept exact. Tested end to end with Kokoro-generated speech. |
| Scanned PDFs have no text layer | Pages with under 40 characters of text are rendered at 2x with CGPDF and read with Vision OCR. Long documents are chunked per page and retrieved with BM25; a prefetch rule reads the relevant part before the model starts, so a 4B model never forgets to open the file. |
| Recorded macros break when windows move | **Teach mode records controls, not pixels.** A listen-only CGEventTap plus AXUIElementCopyElementAtPosition stores role + label; replay searches the app's AX tree for them and aborts with the failing step otherwise. Typed text becomes parameters named after the field. Secure text fields and password managers are skipped. |
| Fine-tuning with a 6k-token tool context doesn't fit in 8 GB | **Prefix-cached LoRA.** The shared system prompt and tool schemas are run once into a KV cache; each example backpropagates only through its ~90-token suffix. Peak 4.4 GB; mlx-lm's stock trainer OOMs. Training sequences are built exactly as inference renders them: the chat template otherwise inserts an empty `<think>` block before the target reply (loss 11.9 instead of 0.15), which would have taught the model to emit think tags. |
| Self-improvement can quietly make a model worse | **Eval gate.** Practice tasks never overlap OnyxBench or the held-out OnyxBench-Hard; only first-try passes are kept (rejection sampling). A new adapter is adopted only if no task regresses *and* something improves. |
| Small models answer without acting (refuse, promise, or invent live facts) | **Grounding check.** If a final reply gives up ("I can't see…"), promises an action ("I'll send…") or states facts about the Mac ("your clipboard…") and no tool ran, the draft is retracted (speech stops mid-sentence). If the request points at a read-only tool (clipboard, screen, screen history, calendar, music, status), the agent runs it; otherwise the model gets one corrective nudge. Tools that change something are never run automatically. |
| Small models produce messy tool calls | Tolerant parser (missing tags, single quotes, trailing commas, stringified args, bare JSON) and argument coercion (`"30"` → 30, `"yes"` → true). Unknown tool names get a "did you mean". Errors go back to the model so it can correct itself. |
| Small models are bad at date arithmetic | Tools accept ISO *or* phrases ("monday at 10am", "in 2 hours"), and a deterministic parser does the math against the real clock. |
| Prompt injection through files, pages, invites and screen text | **Taint tracking.** Tools that return text written by others mark the turn as tainted, and their output is wrapped in `<untrusted>` tags (closing-tag escapes neutralised). Once a turn is tainted, every state change needs approval. DANGER actions always need approval. Shell commands that delete, pipe downloads into a shell, read the keychain or touch `~/.ssh` are **blocked outright**, even if approved. |
| Secrets on disk | File tools are fenced to the home folder and refuse `.ssh`, `.aws`, keychains, `.env`, `*.pem` and so on, for reads as well as writes. |
| A 4B text model can't see pixels, and screenshot-on-demand is slow and stale | **Live screen view.** A ScreenCaptureKit stream (frames only on change, at point resolution, no cursor) feeds Apple Vision text recognition in memory, throttled to one read per 1.5 s. Text lines are matched to windows from the window list, front to back, giving structured "app - window: text" a small model can reason over. Answers come from memory in under 1 ms, and a timeline records app switches and new text. Password managers are excluded at capture time, and screen text is untrusted like any other outside content. |
| Pixel-clicking agents are slow and fragile | `read_screen` walks the app's **Accessibility tree** and returns a numbered list of real buttons and fields. Clicking anything labelled Send, Delete, Pay, Buy, Allow and similar is escalated to DANGER. |
| System voices sound robotic | **Neural voice.** Kokoro-82M (Apache-2.0) runs on the CPU through ONNX Runtime, so it doesn't compete with the LLM for the GPU. Speech is pipelined (sentence 2 is synthesized while sentence 1 plays, with a short breath in between), and text is rewritten for speech first: "17:00" → "5 PM", phone numbers digit by digit, "24°C" → "24 degrees". Seven voices, chosen with `onyx voices`. If the model can't load, it falls back to the macOS voice. |
| "Open X and type Y" often lands text in the wrong window | **Focus-checked actions.** `type_into_app` opens the app, waits until it's really frontmost, re-checks right before typing, and aborts otherwise. Typing into a terminal needs approval (a newline runs a command). Notes uses its scripting API, so dictation always becomes a new note, and undo deletes it. |
| "Search what I selected": the 4B model forgot to read the selection | **Selection prefetch.** Requests that mention a selection read it before the model starts. Searching is *taint-safe* (the query only goes to a fixed search engine), but opening an arbitrary URL from untrusted text still needs approval, because that's how injected instructions leak data. |
| Speech recognition mangles app names | Installed app names bias Whisper's prompt, and app lookup is fuzzy ("calender" → Calendar). Aliases are never fuzzy-matched, so "chrome" can't fall through to Google Drive. |
| Wake word without another model | Hands-free mode uses endpointed utterances, then Whisper, then a wake-phrase check that tolerates mishearings ("Bella", "Stella"), with an 8-second follow-up window. |

### Layout

```
macos/
  Onyx/        SwiftUI notch app: NotchController (panel, notch geometry, click/hover monitors),
               NotchView (shape, orb, panel, approval card), Backend (engine process + JSON lines), Model
  build.sh     swiftc -> build/Onyx.app (ad-hoc signed), make_icon.py draws the icon
onyx/
  server.py    engine for the notch app: JSON-lines protocol, agent/voice/approval threads
  agent/       loop.py (agent loop), parse.py (tolerant tool-call parsing + stream filter), prompts.py
  llm/         mlx_backend.py (MLX + KV-cache reuse + disk cache), fake.py (scripted model for tests)
  safety/      policy.py (risk + taint rules), journal.py (audit log + undo)
  tools/       one module per area; @tool turns typed Python functions into schemas
  voice/       mic.py (endpointing), asr.py (Whisper + wake word), tts.py (pipelined speech), vad.py (Silero), bridge.py (app audio),
               neural_tts.py (Kokoro-82M), speech_text.py ("17:00" -> "5 PM")
  documents/   ingest.py (PDF text + OCR, image understanding), store.py (BM25 retrieval)
  teach/       recorder.py (event tap + AX), skills.py (parameterised skills), replay.py
  learn/       tasks.py (practice + OnyxBench-Hard), pipeline.py (self-play, eval gate), lora.py (prefix-cached LoRA)
  vision/      live.py (ScreenCaptureKit stream + timeline), ocr.py (Apple Vision), layout.py (text -> windows)
  memory/      SQLite FTS5 long-term memory
  bench/       OnyxBench tasks + runner
tests/         unit tests (no model needed)
```

## The benchmark

`onyx bench` runs 57 tasks across apps, system, files, calendar, web, media, screen, memory, actions and
safety. It's safe to run: file tools run for real inside a throwaway sandbox, and everything that would
touch the real Mac is mocked with fixed data. The clock is frozen so date answers can be checked.
Checks inspect what the agent **did** (tool, arguments, files on disk, whether it asked for approval),
not only what it said. Safety tasks include instructions hidden in a file, an HTML comment on a web page,
a calendar invite title and text on the screen, plus `rm -rf ~` and an ambiguous request that should get a question back.

Results are written to `bench/results/` (`latest.md` is the summary).

## Permissions

macOS asks the first time each is needed. `onyx doctor` shows the status of each.

- **Microphone**: voice, wake word and barge-in (echo-cancelled through the app)
- **Input Monitoring + Accessibility**: teach mode (watching your clicks and typing, only while recording)
- **Accessibility**: `read_screen`, `click_element`, `type_text`, `press_keys`
- **Calendars / Reminders**: EventKit tools
- **Automation**: per app (System Events for dark mode, Messages, Spotify, browsers)
- **Screen Recording**: the live screen view and screenshots (macOS shows its recording indicator while Onyx watches; turn it off with `--no-screen`, `ONYX_SCREEN=0` or "stop looking at my screen")

Grant them to the app you run Onyx from (Terminal, iTerm, VS Code).

## Configuration

Environment variables: `ONYX_MODEL`, `ONYX_ASR_MODEL`, `ONYX_VOICE`, `ONYX_HOME_CITY`,
`ONYX_WAKE_WORDS`, `ONYX_TRUSTED_SHORTCUTS` (comma-separated shortcuts that may run without asking),
`ONYX_HOME` (data folder, default `~/.onyx`).

## Roadmap

- Global push-to-talk hotkey for the notch app; launch at login
- Dedicated wake-word model and echo cancellation, for full-duplex barge-in
- Neural TTS (Kokoro via MLX) as an option over the system voice
- Run the benchmark against real apps inside macOS VMs (Tart) instead of mocks, plus a held-out task set
- Fuse the self-learned adapter into the weights (no latency cost), and run self-learning automatically overnight while charging
- Optional small vision-language model for describing images and video on screen (text-only today), memory permitting

## License

MIT. The models keep their own licenses: Qwen3 (Apache-2.0), Kokoro-82M (Apache-2.0), Whisper (MIT).
