<p align="center"><img src="docs/icon.png" width="96" alt="ONYX icon"></p>

<h1 align="center">ONYX</h1>

<p align="center"><b>A private AI assistant that lives in your MacBook's notch.</b><br>
Offline. Native. Yours.</p>

<p align="center">
<a href="https://github.com/iostream4YOU/onyx/releases/latest"><img src="https://img.shields.io/github/v/release/iostream4YOU/onyx?color=black&label=release" alt="Latest release"></a>
<a href="https://github.com/iostream4YOU/onyx/actions/workflows/ci.yml"><img src="https://github.com/iostream4YOU/onyx/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
<img src="https://img.shields.io/badge/macOS-14%2B-black" alt="macOS 14+">
<img src="https://img.shields.io/badge/Apple%20silicon-M1%2B-black" alt="Apple silicon">
<img src="https://img.shields.io/badge/runs-100%25%20on--device-black" alt="On-device">
<img src="https://img.shields.io/badge/license-MIT-black" alt="MIT">
</p>

<p align="center"><img src="docs/demo.gif" width="760" alt="ONYX in the notch: live captions while you talk, an instant result, and heart eyes"></p>

ONYX turns the black notch at the top of a MacBook screen into an assistant you can talk to. Hold a key and speak,
or click the notch and type: it opens apps, searches the web, plays songs, sets alarms and timers, changes volume
and brightness, reads your screen and your PDFs, types for you, and asks before doing anything risky. A language
model, speech recognition, a natural voice and Apple's Vision framework all run **on your Mac**. Nothing you say
leaves it, and there's no account, subscription or server.

**[Install](#install) · [What you can say](#what-you-can-say) · [Features](#features-in-depth) · [How it works](#how-it-works) · [Roadmap](#roadmap)**

## Highlights

- **Instant.** Everyday commands never wait for the AI model: they're understood in under a millisecond and done
  in about 50 ms. The model handles everything else.
- **Hold a key and talk.** Hold right ⌘, speak, let go. Your words appear in the notch *as you say them*. Hold
  right ⌥ to dictate clean text into any app ("um"s removed, "actually, make that 6" applied).
- **It has a face.** Two little eyes under the camera follow your cursor, blink, smile when a task is done, look
  up while thinking, and turn into hearts if you tap them a few times.
- **It understands context.** "Brightness up by 2", then "a bit more", then "max it out": it knows what "it" is.
- **It sees and reads.** "What's on my screen?", "what does this error mean?", or drop in a PDF or scan and ask
  about it, all read on-device.
- **Light on an 8 GB Mac.** It idles at about 38 MB. The model loads in about 4 s only when a question needs it
  (it starts loading while you're still talking) and unloads when idle.
- **Safe and undoable.** Risky actions ask first, text from files and web pages can't take control, and changes
  can be undone, even after a restart.
- **Connected apps.** Read and send Gmail, play playlists in Apple Music, get directions in Maps, and send WhatsApp
  messages in the background. Every email and message opens in an editable card first and goes only when you say so.
- **A Hub window.** Your history, stats, dictation styles, connected apps and settings in one place.
- **It can learn.** Teach it a task by doing it once, or let it fine-tune itself on your Mac, adopting the result
  only if it scores better on tasks it never trained on.

<p align="center"><img src="docs/states.png" width="900" alt="ONYX's notch states: resting eyes, live captions, an instant result, thinking, an approval, an alarm, heart eyes and a timer"></p>

## Install

**You need:** a Mac with Apple silicon (M1 or newer), macOS 14 Sonoma or newer, 8 GB of memory (16 GB is
roomier), about 5 GB of free disk, Xcode Command Line Tools (`xcode-select --install`) and Python 3.11+.

```bash
git clone https://github.com/iostream4YOU/onyx.git
cd onyx
./install.sh
open build/Onyx.app
```

`install.sh` checks your Mac, installs the engine in a local `.venv`, downloads the on-device models once (about
3.3 GB: Qwen3-4B, Parakeet, Kokoro) and builds the notch app. Options: `--applications` copies the app to
/Applications, `--no-models` downloads models on first use instead, and `--sign` creates a local signing
certificate so macOS remembers ONYX's permissions across rebuilds. Keep the cloned folder where it is: the app
runs its engine from there.

**First launch.** Two little eyes appear under the notch, and a matching icon (a pill with eyes) appears in the
menu bar. macOS asks for each permission the first time it's needed, all for the ONYX app: the **Microphone** to
talk, **Accessibility** and **Input Monitoring** for the hold-to-talk keys and dictation, **Screen Recording** for
"what's on my screen?", and Calendars, Reminders or Automation when you first use those.

**Start and quit.** Open `Onyx.app`, or turn on **Open at Login** in the menu bar icon. Quit from that menu (it also
has Open ONYX, Open Hub…, Talk, Speak Replies, Listen for "Onyx", See My Screen Live and Undo), or run `open onyx://quit`.

**Optional: connect Gmail and WhatsApp.** Apple Music and Maps work out of the box. The other two need a one-time
setup, and they're the only parts of ONYX that send anything off your Mac, and only when you approve a message.
- **WhatsApp:** with the WhatsApp app installed, run `.venv/bin/python -m onyx.mac.shortcuts` and click **Add
  Shortcut**. ONYX then sends through WhatsApp's own Send Message action in the background, with no WhatsApp window.
  Without the shortcut it opens the chat and presses Send for you.
- **Gmail:** run `brew install googleworkspace-cli`, put a Google Cloud OAuth client for a desktop app (with the Gmail
  API enabled) at `~/.config/gws/client_secret.json`, then run `gws auth login`. ONYX talks to Gmail with your own
  sign-in. Without it, emails open as drafts in Gmail in your browser.

Open the **Hub** from the menu bar icon to see your history and stats, choose dictation styles, and switch any
connected app off.

## What you can say

Hold **right ⌘** and talk, or click the notch (or tap right ⌘) and type. Hold **right ⌥** to dictate into the app
you're in. Turn on **Listen for "Onyx"** in the menu to use the wake word instead.

| Instant (no model, ~50 ms) | With the on-device model |
|---|---|
| open Calculator · quit Spotify · open YouTube in Brave | what's on my screen? · what does this error mean? |
| search the Avengers trailer on YouTube · play the first video | summarize this PDF · what's the total on this invoice? |
| play Blinding Lights on Apple Music · what's playing? · next song | what's on my calendar tomorrow? |
| volume 30 · increase the brightness by 2 units · a bit more · max it out · mute | what's the weather in Pune? |
| set an alarm for 7 am · snooze · set a timer for 10 minutes | remember that my sister's name is Priya |
| remind me tomorrow at 9 to pay rent · turn on dark mode | open Notes and type buy milk and call mom |
| open my downloads folder · open a new Google Doc · what time is it? | move the newest PDF in Downloads to Documents · undo that |
| any new emails? · send a mail to alex@example.com with subject Sunday saying we meet at 6 | |
| play my favourites playlist · shuffle on · I love this song | |
| route from Pune to Mumbai airport · find coffee near me | |
| text Mom, I'm on my way · WhatsApp Rahul saying running late | |

Ask for a browser you don't have ("open Chrome and search…") and ONYX uses your preferred one instead (the
`browser` setting, or your default browser) and says so.

## Features in depth

**A private voice agent that runs entirely on your Mac.** You talk, it acts: opens apps, manages files,
reads and writes your calendar and reminders, controls music, reads web pages, texts people (with your
OK), and can see and click inside any app through the macOS Accessibility tree. The language model,
speech recognition and a natural neural voice all run locally. Nothing you say leaves the machine.

**It feels instant.** Everyday commands ("open Brave and search the Avengers trailer on YouTube", "volume 30",
"increase the brightness by 2 units", "max it out", "a bit more", "mute", "play Blinding Lights on Apple Music",
"set an alarm for 7 am", "next song", "set a timer for 10 minutes", "remind me tomorrow at 9 to pay rent") never
wait for the language model: a small grammar parses the whole request into tool calls in **under a millisecond**,
they run through the same safety pipeline, and the answer is on screen **~50 ms** after you finish. It remembers what you just adjusted, so after
"brightness up by 2", "max it out" or "a bit more" means the brightness (one "unit" is one key press, 1/16 of the
range). Songs are found in the Apple Music catalog and played in the Music app. Alarms ring in the notch with Snooze
and Stop, and survive a restart. Anything it doesn't fully understand goes to the model as before. Your words appear in the notch *while you speak* (live
captions from NVIDIA Parakeet, ~55–150 ms per update on the CPU).

**Hold a key, talk.** Hold **right ⌘** anywhere, say what you want, let go: it's sent the moment you release,
with no pause detection to wait for. Hold **right ⌥** to dictate into whatever app you're in: filler words are
dropped, spoken corrections applied ("at 5, actually make that 6" → "at 6"; "to Sam, no wait, to Priya"
→ "to Priya"), and "comma", "new line" or "bullet point milk" become punctuation and lists. Password fields
are never typed into. A tap of right ⌘ opens the panel; right-⌘ shortcuts like ⌘C are left alone.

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

**It lives in the notch, and it has a face.** Two little eyes peek out just under the camera. They follow your
cursor anywhere on screen (the far eye narrows as they turn), blink (sometimes twice), glance up and drift while
ONYX thinks, bounce with your voice while it listens, go wide when you call it, turn into ^ ^ when something's done
or droop when it isn't, get sleepy when you leave them alone, and become hearts, with a little burst of hearts,
if you tap them a few times. They tint with what ONYX is doing. The notch grows only as much as it needs. One shape springs between states: a caption row while you talk
(settled words in white, new ones lighter until they settle), a status line with a moving glint while it works,
a soft rotating glow while the model thinks, a result card with a bright comet that runs once around the edge
when something's done (a shake when it isn't), approvals with Allow/Deny right in the notch, a countdown in
the wings for timers, and the album art of what Apple Music or Spotify is playing, which opens into a card tinted
with the cover's colours when you hover. Click it for the full panel: chat, tools, files, settings.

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
| Instant commands (no model) | parse < 1 ms; request to answer **~50 ms** (e.g. "what time is it" 47 ms, a YouTube search in Brave 41 ms in-engine) |
| Speech to text | **Parakeet TDT 0.6B v3** (int8, CPU): 53 ms for 1.5 s of speech, 152 ms for 7 s. Whisper small.en on the GPU: 637–764 ms for the same clips |
| Live check on the real app | **33/33**: every instant command (volume and brightness units, follow-ups, mute, dark mode, apps, songs, timers, alarms) plus screen, weather, calendar, memory and math through the model |
| Idle footprint | app 1.1% CPU / 36 MB, engine 0.1% CPU / 38 MB |
| Engine memory while idle | **3.4 GB → 37 MB**: the model loads on demand (**3.7 s** cold on a loaded 8 GB Mac, from the local copy without asking the Hub; started while you're still talking) and unloads after 5 idle minutes |
| App start to ready | ~7 s → **1.2 s** (nothing heavy loads at launch) |
| Prompt cache (6.2k tokens) | **945 MB → 504 MB** with an 8-bit KV cache (first token 86 → 95 ms warm, decode 24 → ~21 tok/s; greedy OnyxBench 56/57 unchanged, Hard 17 → 16 of 20) |
| Model after idle on 8 GB | macOS compresses the idle model (2.9 of 3.9 GB measured): first token **17–25 s** cold → **1.6 s** with warm-up on intent |
| Self-learning training | prefix-cached LoRA, peak **4.4 GB** with the full 6,197-token tool context |
| Unit tests | 191 (incl. real-speech barge-in, hold-to-talk with live captions, dictation cleanup, scanned-PDF OCR, teach-mode replay, the eval gate) |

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

## Developer setup and the command line

`install.sh` does all of this; by hand it's:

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

Or double-click `build/Onyx.app` (drag it to the Dock if you like). ONYX is running when two little eyes sit
under the camera, and a matching icon (a pill with eyes) is in the menu bar. **Quit** from that menu bar icon
(it also has Open ONYX, Talk, Speak Replies, Listen for "Onyx", See My Screen Live, **Open at Login** and Undo),
or with `open onyx://quit`. Keep the project folder in place: the app runs its engine from there.

Hold right ⌘ and talk, hold right ⌥ to dictate, tap right ⌘ or click the notch to open the panel, or say "Onyx"
(alone, or followed by the request: "Onyx, what's on my screen?"). Esc or a click elsewhere closes the panel. Shortcuts, Raycast or a keyboard shortcut can
drive it with links: `onyx://open`, `onyx://listen`, `onyx://ask?q=...`, `onyx://close`, `onyx://quit`.
Permissions (microphone, Screen Recording, Accessibility, Calendars) belong to the **ONYX** app. Run
`macos/make_signing_cert.sh` once: it creates a local self-signed code-signing certificate, and builds signed with it
keep their permissions across rebuilds (an ad-hoc signature changes every build, so macOS would ask again each time).

The first run downloads `mlx-community/Qwen3-4B-Instruct-2507-4bit` (2.3 GB), Parakeet TDT 0.6B v3 (0.6 GB) and Kokoro-82M (0.3 GB), unless `install.sh` already did.

Attach files: **+** in the notch, drag onto the notch, ⌘V an image, or `onyx ask --attach scan.pdf "what's the total?"`.
Teach: "Onyx, watch me" (or the record button), do the task, "Onyx, done"; then "Onyx, run post standup".
Self-learning: quit the notch app, then `onyx learn` (about 40 minutes); `onyx learn --status` shows before/after,
`onyx learn --rollback` returns to the base model. Turn on the brain icon to let ONYX learn from your own requests.

Choose a voice: `onyx voices --play` to hear them all, then `onyx voices bm_george --set`.

Preferred browser: when you name a browser you don't have ("open Chrome and search…"), ONYX uses yours instead
and says so. It's the `browser` setting in `~/.onyx/settings.json` (e.g. `"Brave Browser"`), or `ONYX_BROWSER`,
falling back to the Mac's default browser.

Live check (with ONYX running): `.venv/bin/python scripts/live_check.py [--model]` drives the real app through
`onyx://ask` and verifies the effect on the Mac (volume and brightness levels, apps opening and quitting, Music
playing, alarms ringing), then restores your settings.

Other commands: `onyx ask "set a timer for 10 minutes"` (one-shot, good for a hotkey via Shortcuts),
`onyx undo`, `onyx log` (action audit log), `onyx memory`, `onyx stats` (latency from real use),
`onyx tools`, `onyx bench`.

Things to try:

> open notes · set the volume to 30 · increase the brightness by 2 units · max it out · a bit more · mute ·
> play Blinding Lights on Apple Music · what's playing? · set an alarm for 7 am · snooze · cancel my alarms · what's on my calendar tomorrow? · remind me to call mom tomorrow at 5pm ·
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
| A 4B model takes seconds for "volume 30" | **Instant commands.** A conservative grammar (`agent/fastpath.py`) handles open/quit apps and sites, searches on a named site or browser, volume, dark mode, timers, music, reminders, "play X on YouTube" and "play the first video". Compound requests are split at "and/then" only where *every* part parses ("open Brave and search X on YouTube" becomes one step: the YouTube search opened in Brave). Steps run through the agent's own pipeline (policy, approval, journal, undo) and are written to the conversation history, so the model understands a follow-up. A query that hides a second instruction or points at the screen ("search for that error") goes to the model. |
| Whisper on the GPU takes ~0.7 s per pass: too slow to caption speech live | **Parakeet TDT 0.6B v3** through ONNX Runtime on the CPU (the Core ML provider was ~4x slower here: it split the graph into 300+ partitions). 5x faster than Whisper on the GPU for the same clips, so the utterance in progress is re-transcribed every 0.3 s and shown as you speak; a stale caption is dropped by utterance id. The wake word is spotted in those captions, so the notch opens while you're still talking. Whisper stays as the fallback. |
| On an 8 GB Mac the idle model is compressed by macOS and the next answer starts 20 s late | **Warm-up on intent.** The moment you press the talk key, click the mic, open the panel or say the wake word, one token runs through the cached prompt in the background (under the same lock as generation), touching every weight and the whole KV cache while you're still speaking or typing. The voice model is never loaded while the LLM generates, so they don't fight over memory. |
| A 3.4 GB model kept loaded "just in case" makes the whole Mac swap | **The model loads on demand** (`llm/lazy.py`). Instant commands never need it, so it loads only for real questions, and unloads after 5 idle minutes. Reloading from disk (weights plus the 0.5 GB prompt-cache file) beats paging a compressed model back in, and it starts *while you're still talking*: the live caption is checked against the instant-command grammar and, if it won't match, the model begins loading (the same for typing in the panel). |
| The mic meter redrew the entire UI 30 times a second | Fast-changing values (voice level, frequency bands, where the eyes look) live in their own small observable objects, so only the waveform and the eyes redraw, never the panel or the conversation. The face is one Metal layer (`drawingGroup`), and every animation timeline pauses when hidden. |
| 8 GB is shared with everything else you run | **A memory diet.** The prompt cache is quantized to 8 bits (945 → 504 MB; greedy OnyxBench unchanged at 56/57, OnyxBench-Hard 16/20 vs 17/20; `ONYX_KV_BITS=16` restores it); speech recognition unloads after 2 idle minutes (it reloads in 0.9 s while audio is buffered) and the voice after 10; the engine logs MLX memory after every model request. The voice stays at full precision: the 8-bit Kokoro export measurably changed the sound and the fp16 one ran 3x slower on the CPU. |
| Notch apps stutter when the window resizes mid-animation | **The window never changes size.** It's as big as the largest state and fully transparent; only the SwiftUI shape springs (a livelier spring growing, a damped one shrinking). The panel ignores the mouse except while the pointer is over the island, tracked with global and local mouse monitors, so clicks pass straight through everywhere else. Animation timelines pause when their view is hidden. |
| AppleScript can't play a song that isn't in your library | **Catalog playback through the UI.** The song is found with Apple's public search, its Apple Music link opens in the Music app (which selects that track's row), and ONYX presses that row's own Play button through the Accessibility tree, then confirms Music is really playing it. Songs already in your library are played directly. |
| macOS's Clock app only takes alarms from a Shortcut you build yourself | **ONYX's own alarms**: saved to disk and re-armed on launch, ringing with a sound and a card in the notch (Snooze, Stop), or stopped by voice. "7 am" at 3 pm means tomorrow; "in 20 minutes" is exact to the second. |
| Music info usually means polling AppleScript | Apple Music and Spotify post a **distributed notification** on every play, pause and track change, so the notch updates instantly with no polling; AppleScript is used once per track for the cover art. The card's tint is the cover's most colourful sample (an average turns grey). |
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
  Onyx/        SwiftUI notch app: NotchController (fixed transparent panel, pointer hit-testing),
               Island (compact states: captions, status, results, approvals, timer, comet ring, glow),
               Face (the eyes, gaze, blinking, moods; fast-changing meters), NotchView (shape, full panel),
               HotKeys (hold right ⌘ / right ⌥, a listen-only event tap), NowPlaying (Music/Spotify),
               AudioIO (echo-cancelled mic, FFT bands), Backend (engine process + JSON lines), Model
  build.sh     swiftc -> build/Onyx.app (ad-hoc signed), make_icon.py draws the icon
onyx/
  server.py    engine for the notch app: JSON-lines protocol, agent/voice/approval threads
  agent/       loop.py (agent loop), fastpath.py (instant commands), parse.py (tolerant tool-call parsing), prompts.py
  llm/         mlx_backend.py (MLX, 8-bit KV cache, prefix reuse, disk cache), lazy.py (load on demand, unload when idle), fake.py
  safety/      policy.py (risk + taint rules), journal.py (audit log + undo)
  tools/       one module per area; @tool turns typed Python functions into schemas
  voice/       asr.py (Parakeet / Whisper + wake word), dictation.py (cleanup + typing), tts.py (pipelined speech), vad.py (Silero), bridge.py (app audio), mic.py,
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
- **Accessibility**: the hold-to-talk keys and dictation (ONYX.app), `read_screen`, `click_element`, `type_text`, `press_keys`
- **Calendars / Reminders**: EventKit tools
- **Automation**: per app (System Events for dark mode, Messages, Music/Spotify for controls and cover art, browsers)
- **Screen Recording**: "what's on my screen?", the live screen view and screenshots (macOS shows its recording indicator while Onyx watches; turn it off with `--no-screen`, `ONYX_SCREEN=0` or "stop looking at my screen")

Grant them to the app you run Onyx from (Terminal, iTerm, VS Code).

## Configuration

Environment variables: `ONYX_MODEL`, `ONYX_ASR_MODEL`, `ONYX_VOICE`, `ONYX_HOME_CITY`,
`ONYX_WAKE_WORDS`, `ONYX_TRUSTED_SHORTCUTS` (comma-separated shortcuts that may run without asking),
`ONYX_HOME` (data folder, default `~/.onyx`).

## Roadmap

ONYX 1.1 added connectors (Gmail, Apple Music, Maps, WhatsApp) and the Hub window. ONYX 1.0 is the foundation: a fast, private agent with a face. Ideas for what comes next, roughly in order:

**Smarter**
- A bigger brain on bigger Macs: pick the model by memory (Qwen3-8B on 16 GB, a 1.7B on 8 GB for speed)
- Fuse the self-learned adapter into the weights (no per-request cost), and let ONYX practise overnight while charging
- A small vision-language model, so "what's in this photo?" or a chart on screen is understood visually, not only as text
- Multi-step plans that survive interruptions ("book the usual table, then text Priya the time")
- Hindi and other languages: Parakeet already covers 25 European languages, and Whisper covers Hindi

**More useful**
- A clipboard shelf and a file shelf in the notch, quick controls (Wi-Fi, Bluetooth, Focus), pinned apps
- Native Clock-app alarms and Calendar invites, Mail and Messages summaries (always with approval to send)
- Spotify and YouTube Music playback, and playing albums by name
- Shortcuts integration both ways: ONYX can run any of your Shortcuts (it already uses one for WhatsApp), and Shortcuts can ask ONYX
- More Hub settings: custom hotkeys, voice choice, eye colour

**Easier to get**
- A signed and notarized download with the engine bundled, so no terminal is needed
- Automatic updates, and a first-run tour that explains each permission as it's requested

**Verified**
- Run OnyxBench against real apps in macOS virtual machines instead of mocks, with a held-out task set

## License

MIT. The models keep their own licenses: Qwen3 (Apache-2.0), Kokoro-82M (Apache-2.0), Whisper (MIT).
Speech recognition uses NVIDIA Parakeet TDT 0.6B v3, licensed under CC-BY-4.0 (int8 ONNX export by istupakov).

## Author

Built by [@iostream4YOU](https://github.com/iostream4YOU). Issues, ideas and pull requests are welcome.
