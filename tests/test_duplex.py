"""Full-duplex voice: the app audio bridge, cancellation, and the conversation loop end to end."""

import base64
import io
import json
import threading
import time

import numpy as np
import pytest

from onyx.agent.loop import Agent
from onyx.llm.fake import ScriptedLLM
from onyx.server import Server
from onyx.tools import load_all
from onyx.voice.bridge import BLOCK, AppAudio


def b64(pcm_float):
    return base64.b64encode((np.clip(pcm_float, -1, 1) * 32767).astype(np.int16).tobytes()).decode()


def test_bridge_rechunks_mic_audio_into_30ms_blocks():
    a = AppAudio(lambda *a, **k: None)
    a.feed_mic(b64(np.zeros(700)))
    a.feed_mic(b64(np.zeros(300)))
    blocks = [a.read(0.01) for _ in range(3)]
    assert [len(b) for b in blocks if b is not None] == [BLOCK, BLOCK]  # 1000 samples -> 2 blocks + 40 carried


def test_bridge_playback_waits_for_the_app_and_stops_on_barge_in():
    sent = []
    a = AppAudio(lambda kind, **d: sent.append((kind, d)))

    def app():  # pretend to be the Swift app acknowledging each chunk
        done = 0
        while done < 4:
            ids = [d["id"] for k, d in sent if k == "play"]
            for i in ids[done:]:
                a.on_played(i)
                done += 1
            time.sleep(0.005)

    threading.Thread(target=app, daemon=True).start()
    a.play(np.zeros(24000), 24000, lambda: False)  # 1 s -> four 0.25 s chunks
    assert [k for k, _ in sent].count("play") == 4

    sent.clear()
    stop = threading.Event()
    threading.Timer(0.05, stop.set).start()
    t = time.perf_counter()
    a.play(np.zeros(24000 * 5), 24000, stop.is_set)  # never acknowledged; cancelled instead
    assert time.perf_counter() - t < 0.5 and sent[-1][0] == "stop_audio"


def test_talking_over_a_request_cancels_it():
    cancel = threading.Event()

    def slow_reply(messages):
        cancel.set()  # the user starts talking while the model is generating
        return "This is a long answer that should never be finished."

    r = Agent(ScriptedLLM(slow_reply), load_all()).run("tell me a story", cancel=cancel)
    assert r.cancelled and r.text == ""


# ---------------------------------------------------------------- end to end with real speech


def _speech(text):
    try:
        from onyx.voice.neural_tts import KokoroVoice

        v = KokoroVoice(allow_download=False)
    except Exception:
        pytest.skip("neural voice model not downloaded")
    audio = v.synth(text)
    idx = np.arange(0, len(audio), 24000 / 16000)  # 24 kHz -> 16 kHz
    return np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)


_ASR = []


def _server():
    _speech("check")  # skip before loading speech recognition (which may download a model) if there's no voice
    try:
        from onyx.voice.asr import Transcriber

        if not _ASR:  # one recogniser for all tests: loading a fresh one each time is slow and memory-hungry
            _ASR.append(Transcriber())  # Parakeet if available, else Whisper
        asr = _ASR[0]
    except Exception:
        pytest.skip("speech recognition model not downloaded")
    buf = io.StringIO()
    s = Server(buf)
    s.asr = asr
    s.hands_free = True  # the wake word is opt-in; these tests exercise it
    s.audio.ready = True
    s.audio.aec = True
    return s, buf


def _feed(s, audio, realtime=False, pace=0.01):
    silence = np.zeros(16000, dtype=np.float32)
    stream = np.concatenate([silence[:4800], audio, silence])
    for i in range(0, len(stream), 1600):  # 100 ms packets, like the app sends
        s.audio.feed_mic(b64(stream[i : i + 1600]))
        if realtime:
            time.sleep(pace)


def test_wake_word_request_end_to_end():
    s, buf = _server()
    speech = _speech("Onyx, what's on my calendar today?")
    t = threading.Thread(target=s._duplex, daemon=True)
    t.start()
    _feed(s, speech)
    item = s.requests.get(timeout=30)
    s.audio.ready = False
    assert item[1] == "voice" and "calendar" in item[0].lower()
    events = [json.loads(l)["type"] for l in buf.getvalue().splitlines()]
    assert "wake" in events and "heard" in events


def test_barge_in_stops_onyx_mid_sentence():
    s, buf = _server()

    class TalkingSpeaker:
        speaking = True
        stopped = False

        def stop(self):
            self.stopped = True
            self.speaking = False

    s.speaker = TalkingSpeaker()
    speech = _speech("Wait, stop. Open Spotify instead.")
    t = threading.Thread(target=s._duplex, daemon=True)
    t.start()
    _feed(s, speech, realtime=True)
    item = s.requests.get(timeout=30)
    s.audio.ready = False
    assert s.speaker.stopped
    assert "spotify" in item[0].lower()  # no wake word needed when interrupting
    events = [json.loads(l) for l in buf.getvalue().splitlines()]
    assert any(e["type"] == "barge_in" and e["during"] == "speaking" for e in events)


def test_hold_to_talk_streams_live_captions_then_sends_on_release():
    s, buf = _server()
    s.hands_free = False  # no wake word: the held key is what addresses ONYX
    speech = _speech("Open Safari and search for the weather in Pune.")
    t = threading.Thread(target=s._duplex, daemon=True)
    t.start()
    s.handle({"type": "ptt_start"})
    _feed(s, speech, realtime=True, pace=0.05)
    time.sleep(0.4)  # a pause while the key is still held does not end the request
    assert s.requests.empty()
    s.handle({"type": "ptt_end"})
    item = s.requests.get(timeout=30)
    s.audio.ready = False
    assert item[1] == "ptt" and "safari" in item[0].lower() and "weather" in item[0].lower()
    events = [json.loads(l) for l in buf.getvalue().splitlines()]
    partials = [e["text"] for e in events if e["type"] == "partial"]
    assert partials, "no live captions while speaking"
    assert any(e["type"] == "status" and e["state"] == "listening" for e in events)


def test_held_key_releases_directly_to_final_transcription(monkeypatch):
    s = Server(io.StringIO())
    s.hands_free = False
    s.audio.ready = True
    s.handle({"type": "ptt_start"})
    block = np.ones(BLOCK, dtype=np.float32)
    tail = np.full(BLOCK + 160, 0.5, dtype=np.float32)
    reads = 0

    def read(timeout):
        nonlocal reads
        reads += 1
        if reads == 20:
            s.handle({"type": "mic", "pcm": b64(tail)})
            s.handle({"type": "ptt_end"})
            s.handle({"type": "mic", "pcm": b64(np.full(BLOCK, -0.5, dtype=np.float32))})
        return block

    def final(audio, engaged, strip_wake_word, mode):
        assert engaged and mode == "command"
        assert not s.audio.ready
        assert '"type": "mic_off"' in s.out.getvalue()
        assert np.array_equal(audio[:20 * BLOCK], np.tile(block, 20))
        assert np.allclose(audio[20 * BLOCK:], tail, atol=1 / 16384)
        s.quit.set()

    monkeypatch.setattr(s.audio, "read", read)
    monkeypatch.setattr(s, "_handle_utterance", final)
    monkeypatch.setattr("onyx.voice.vad.SpeechDetector", lambda: pytest.fail("Unnecessary VAD during held key"))
    s._duplex()


@pytest.mark.parametrize("cancel", [False, True])
def test_release_while_busy_shuts_manual_mic_and_keeps_wake_mode_if_enabled(cancel):
    for hands_free in (False, True):
        s = Server(io.StringIO())
        s.hands_free = hands_free
        s.audio.ready = True
        s.handle({"type": "ptt_start"})
        s.busy.set()
        s.handle({"type": "ptt_cancel" if cancel else "ptt_end"})
        s._end_ptt(keep_state=not cancel)
        assert not s.listen_now.is_set()
        assert s.audio.ready == hands_free


def test_dictation_types_cleaned_text_instead_of_asking(monkeypatch):
    typed = []
    monkeypatch.setattr("onyx.voice.dictation.insert", lambda text: typed.append(text) or "ok")
    s, buf = _server()
    s.hands_free = False
    speech = _speech("Um, we launch on Monday, actually make that Tuesday.")
    t = threading.Thread(target=s._duplex, daemon=True)
    t.start()
    s.handle({"type": "dictate_start"})
    _feed(s, speech, realtime=True, pace=0.02)
    s.handle({"type": "dictate_end"})
    deadline = time.time() + 30
    while not typed and time.time() < deadline:
        time.sleep(0.05)
    s.audio.ready = False
    assert typed and "tuesday" in typed[0].lower() and "monday" not in typed[0].lower()
    assert not typed[0].lower().startswith("um")
    assert s.requests.empty()  # dictation never becomes a request
    events = [json.loads(l) for l in buf.getvalue().splitlines()]
    assert any(e["type"] == "dictation" and e["ok"] for e in events)
