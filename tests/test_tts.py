import threading
import time

import numpy as np

from onyx.voice.speech_text import to_speech
from onyx.voice.tts import Speaker


class FakeEngine:
    neural = True
    sample_rate = 1000
    voice = "fake"
    name = "fake"

    def __init__(self, delay=0.0):
        self.delay = delay
        self.texts = []

    def synth(self, text):
        time.sleep(self.delay)
        self.texts.append(text)
        return np.ones(len(text) * 10, dtype=np.float32)


def make(delay=0.0, play_delay=0.0):
    played = []

    def output(audio, sr, cancelled):
        for _ in range(5):
            if cancelled():
                return
            time.sleep(play_delay / 5)
        played.append(len(audio))

    eng = FakeEngine(delay)
    return Speaker(engine=eng, output=output), eng, played


def test_sentences_stream_in_order_and_speaking_tracks_the_queue():
    sp, eng, played = make()
    for chunk in ["Spotify is ", "open. Now play", "ing your ", "mix! Enj", "oy"]:
        sp.feed(chunk)
    sp.flush()
    sp.wait(5)
    assert eng.texts == ["Spotify is open.", "Now playing your mix!", "Enjoy"]
    assert len(played) == 3 and not sp.speaking


def test_synthesis_overlaps_playback():
    """Sentence 2 must be synthesized while sentence 1 is still playing (checked by ordering, not wall time)."""
    log = []

    class Eng(FakeEngine):
        def synth(self, text):
            log.append(("synth-start", text))
            return super().synth(text)

    def output(audio, sr, cancelled):
        log.append(("play-start", len(audio)))
        time.sleep(0.15)
        log.append(("play-end", len(audio)))

    sp = Speaker(engine=Eng(delay=0.02), output=output)
    sp.say("One. Two. Three.")
    sp.wait(10)
    first_play_end = log.index(next(e for e in log if e[0] == "play-end"))
    second_synth = log.index(("synth-start", "Two."))
    assert second_synth < first_play_end


def test_stop_cuts_speech_off_quickly():
    sp, eng, played = make(delay=0.02, play_delay=0.3)
    sp.say("First sentence here. Second one. Third one. Fourth one.")
    time.sleep(0.1)
    t = time.perf_counter()
    sp.stop()
    sp.wait(2)
    assert time.perf_counter() - t < 0.4 and not sp.speaking
    assert len(played) < 4


def test_text_is_rewritten_for_speech():
    assert to_speech("Meeting at 17:00, it's 24°C.") == "Meeting at 5 PM, it's 24 degrees."
    assert to_speech("Text +15551234567 now") == "Text plus 1, 5 5 5, 1 2 3, 4 5 6 7 now"
    assert to_speech("**Done** 18% of 2450") == "Done 18 percent of 2450"
    assert to_speech("Lunch on 2026-11-29T13:00") == "Lunch on November 29 at 1 PM"
    assert to_speech("See https://www.github.com/me/repo") == "See github.com"
    assert to_speech("Code: 8:30 am stays") == "Code: 8:30 am stays"
