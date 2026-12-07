"""The on-demand model: loads on first use, replays the prefill, unloads when idle, never mid-generation."""

import threading
import time

from onyx.llm.lazy import LazyLLM


class FakeModel:
    loads = 0

    def __init__(self):
        FakeModel.loads += 1
        self.prefilled = None
        self.name = "fake"
        self.sampler = "default"

    def prefill(self, messages, tools, cache_dir=None):
        self.prefilled = (messages, tools, cache_dir)

    def generate(self, messages, tools, on_delta=None, max_tokens=None):
        time.sleep(0.05)
        return "hi", None

    def memory(self):
        return {"active": 1, "cache": 0, "peak": 1}


def test_loads_on_first_use_and_replays_the_prefill():
    FakeModel.loads = 0
    states = []
    llm = LazyLLM(FakeModel, idle_s=0, on_state=states.append)
    assert llm.prefill([{"role": "system", "content": "s"}], [{"t": 1}], cache_dir="/c") == 0.0
    assert not llm.loaded and FakeModel.loads == 0  # nothing loaded at startup
    assert llm.generate([], [])[0] == "hi"
    assert llm.loaded and FakeModel.loads == 1
    assert llm._llm.prefilled == ([{"role": "system", "content": "s"}], [{"t": 1}], "/c")
    llm.generate([], [])
    assert FakeModel.loads == 1 and states == ["loading", "loaded"]


def test_unloads_when_idle_and_reloads_on_demand():
    FakeModel.loads = 0
    llm = LazyLLM(FakeModel, idle_s=0)
    llm.generate([], [])
    assert llm.unload() and not llm.loaded and llm.memory()["active"] == 0
    llm.generate([], [])
    assert FakeModel.loads == 2


def test_never_unloads_in_the_middle_of_a_generation():
    started, release = threading.Event(), threading.Event()

    class SlowModel(FakeModel):  # holds the generation open until the test says so, no timing guesses
        def generate(self, messages, tools, on_delta=None, max_tokens=None):
            started.set()
            release.wait(5)
            return "hi", None

    llm = LazyLLM(SlowModel, idle_s=0)
    t = threading.Thread(target=llm.generate, args=([], []))
    t.start()
    assert started.wait(5)
    assert llm.unload() is False  # busy
    release.set()
    t.join()
    assert llm.unload() is True


def test_warm_loads_ahead_of_the_request():
    FakeModel.loads = 0
    llm = LazyLLM(FakeModel, idle_s=0)
    llm.warm()
    assert llm.loaded and FakeModel.loads == 1
