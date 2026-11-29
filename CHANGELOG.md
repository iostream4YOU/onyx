# Changelog

## 1.0.0 (2026-11-29)

The first release: a private AI assistant that lives in the MacBook notch and runs entirely on the Mac.

### The notch
- One black shape that grows only as much as it needs, springing between states: live captions while you talk,
  a working status with a glint, a glow while the model thinks, a result card with a comet around the edge
  (a shake when something fails), approvals with Allow/Deny, timer countdowns, ringing alarms with Snooze/Stop,
  and the album art of what Apple Music is playing, which opens into a card tinted with the cover's colours.
- A face: two eyes under the camera that follow the cursor anywhere on screen, blink, smile when a task is done,
  look up while thinking, bounce with your voice, get sleepy, and turn into hearts after a few taps.
- A menu bar icon with Open, Talk, Speak Replies, Listen for "Onyx", See My Screen Live, Open at Login, Undo and Quit.
- A fixed, transparent window: nothing resizes mid-animation, and clicks pass through except over the notch.

### Talking to it
- Hold right ⌘ to talk (sent the moment you let go) and right ⌥ to dictate into any app, with cleanup of filler
  words, spoken corrections ("at 5, actually make that 6"), punctuation and lists. Never into password fields.
- Live captions while you speak, from NVIDIA Parakeet on the CPU (about 55–150 ms per update).
- A natural on-device voice (Kokoro-82M) that you can interrupt mid-sentence (echo-cancelled full duplex).
- Optional "Onyx" wake word. The microphone is off unless you're talking to ONYX.

### Instant commands (no model, about 50 ms)
- Open and quit apps; search on a named site or browser; play songs from the Apple Music catalog; play/pause/skip;
  what's playing; volume and brightness (absolute, max/min, or by keyboard "units"); mute; dark mode; timers;
  alarms (snooze, stop, cancel, list); reminders; folders; time and date.
- Follow-ups understand context: after "brightness up by 2", "a bit more" and "max it out" mean the brightness.
- A browser you don't have falls back to your preferred one ("Google Chrome isn't installed, so I used Brave").

### The on-device model
- Qwen3-4B (4-bit, MLX) with 57 tools: screen understanding, files, calendar, reminders, notes, web pages,
  weather, memory, messages (with approval), Accessibility clicking and typing, teach-mode skills.
- Loaded on demand and unloaded when idle: the engine idles at about 38 MB. Loading starts while you're still
  talking or typing if the request won't be an instant command; a cold load takes about 4 s.
- 8-bit KV cache (prompt cache 945 MB → 504 MB), on-disk prompt cache, prefix reuse across turns.

### Trust
- Risk levels on every tool, approvals for anything irreversible, taint tracking for text from files, pages and
  the screen, a shell blocklist, a home-folder file fence, and an undo journal that survives restarts.

### Learning
- Teach mode: do a task once and ONYX replays it through the Accessibility tree.
- Self-learning: on-device LoRA with a prefix-cached trainer that fits 8 GB, adopted only if it beats the current
  model on held-out tasks (OnyxBench-Hard 14 → 17 of 20 in one run).

### Measured on an 8 GB M2 MacBook Air
- Greedy OnyxBench 56/57 and OnyxBench-Hard 16/20; live check on the real app 33/33; 191 unit tests.
- App ready 1.2 s after launch; idle at about 1% CPU (app) and 0.1% (engine).

### Install
```bash
git clone https://github.com/iostream4YOU/onyx.git && cd onyx && ./install.sh && open build/Onyx.app
```
Needs Apple silicon, macOS 14+, Xcode Command Line Tools and Python 3.11+. The models (about 3.3 GB) download once.
