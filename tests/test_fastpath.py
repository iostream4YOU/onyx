"""Instant commands: parsing, and running through the agent's safety pipeline without the model."""

import pytest

from onyx.agent import fastpath
from onyx.agent.loop import Agent
from onyx.llm.fake import ScriptedLLM
from onyx.mac.osa import MacError
from onyx.tools import load_all

INSTALLED = {"calculator": "Calculator", "notes": "Notes", "safari": "Safari", "brave browser": "Brave Browser",
             "music": "Music", "spotify": "Spotify", "textedit": "TextEdit"}


@pytest.fixture(autouse=True)
def fake_apps(monkeypatch):
    def resolve(name):
        n = name.lower().strip()
        n = {"brave": "brave browser", "chrome": "google chrome", "apple music": "music"}.get(n, n)
        if n in INSTALLED:
            return INSTALLED[n], f"/Applications/{INSTALLED[n]}.app"
        raise MacError(f"I couldn't find an app called '{name}'.")

    monkeypatch.setattr("onyx.tools.apps.resolve_app", resolve)


def steps(text, voice=False):
    p = fastpath.parse(text, voice=voice)
    return None if p is None else [(s.tool or s.label, s.args) for s in p.steps]


@pytest.mark.parametrize("text,expected", [
    ("Yeah. What time is it?", [("clock", {})]),
    ("Launch Calculator please", [("open_app", {"name": "Calculator"})]),
    ("hey onyx, can you open notes", [("open_app", {"name": "Notes"})]),
    ("set the volume to 30", [("set_volume", {"level": 30})]),
    ("volume 45%", [("set_volume", {"level": 45})]),
    ("turn on dark mode", [("set_dark_mode", {"enabled": True})]),
    ("turn off dark mode", [("set_dark_mode", {"enabled": False})]),
    ("set a timer for 10 minutes", [("set_timer", {"minutes": 10.0})]),
    ("5 minute timer for tea", [("set_timer", {"minutes": 5.0, "label": "Tea"})]),
    ("timer for 30 seconds", [("set_timer", {"minutes": 0.5})]),
    ("next song", [("control_music", {"action": "next"})]),
    ("pause the music", [("control_music", {"action": "pause"})]),
    ("search best ramen in tokyo", [("search_web", {"query": "best ramen in tokyo"})]),
    ("search best ramen in tokyo on brave", [("search_web", {"query": "best ramen in tokyo", "browser": "Brave Browser"})]),
    ("search lo-fi on youtube", [("open_url", {"url": "https://www.youtube.com/results?search_query=lo-fi"})]),
    ("open youtube in safari", [("open_url", {"url": "youtube", "browser": "Safari"})]),
    ("open a new google doc", [("open_url", {"url": "https://docs.new"})]),
    ("remind me tomorrow at 9am to pay rent", [("create_reminder", {"title": "Pay rent", "due": "tomorrow at 9am"})]),
    ("remind me to call mom at 6", [("create_reminder", {"title": "Call mom", "due": "at 6"})]),
    ("quit spotify", [("quit_app", {"name": "Spotify"})]),
    ("play billie jean on youtube", [("youtube", {"query": "billie jean"})]),
])
def test_parses_common_commands(text, expected):
    assert steps(text) == expected


def test_compound_request_from_the_nixi_demo_becomes_one_step():
    # "open Brave and search X in YouTube": open the YouTube search in Brave (opening Brave is implied).
    assert steps("Hey Onyx, can you open Brave and search up Avengers Doomsday trailer in YouTube?") == [
        ("open_url", {"url": "https://www.youtube.com/results?search_query=Avengers+Doomsday+trailer",
                      "browser": "Brave Browser"})]


def test_a_browser_that_is_not_installed_is_replaced_by_the_preferred_one(monkeypatch):
    monkeypatch.setenv("ONYX_BROWSER", "Brave Browser")  # "use Brave instead of Chrome"
    p = fastpath.parse("open chrome and search up the avengers trailer in youtube")
    assert [s.tool for s in p.steps] == ["open_url"] and p.steps[0].args["browser"] == "Brave Browser"
    assert p.summary == "Google Chrome isn't installed, so searching YouTube for the avengers trailer in Brave."
    assert steps("open chrome") == [("open_app", {"name": "Brave Browser"})]
    assert steps("search best laptops on chrome") == [("search_web", {"query": "best laptops", "browser": "Brave Browser"})]
    assert steps("open youtube in chrome") == [("open_url", {"url": "youtube", "browser": "Brave Browser"})]


def test_tools_fall_back_to_the_preferred_browser_too(monkeypatch):
    # the model may still ask for Chrome: open_app / open_url / search_web use the preferred browser instead
    monkeypatch.setenv("ONYX_BROWSER", "Brave Browser")
    from onyx.tools.apps import resolve_browser

    app, _, note = resolve_browser("chrome")
    assert app == "Brave Browser" and note == "Google Chrome isn't installed, so I used Brave Browser."
    assert resolve_browser("safari")[2] == ""  # an installed browser is used as asked


def test_sequences_keep_their_order():
    assert steps("open notes and type hello world", voice=True) == [
        ("open_app", {"name": "Notes"}), ("type_text", {"text": "hello world"})]
    assert steps("type hello world") is None  # typing only by voice: a typed request would land in ONYX itself


def test_explicit_notes_command_preserves_the_literal_body():
    body = "Hi everyone. Call U2, and then check in now!"
    assert steps("Open Notes and write a note that says, " + body, voice=True) == [
        ("write_note", {"text": body})]


def test_play_song_resumes_matching_current_track_without_searching(monkeypatch):
    from onyx.tools import media

    monkeypatch.setattr(media, "_resume_current_track", lambda query: "Blinding Lights by The Weeknd")
    monkeypatch.setattr(media, "_library_play", lambda query: pytest.fail("already loaded"))
    assert media.play_song("Blinding Lights") == "Playing Blinding Lights by The Weeknd in Apple Music."


def test_music_catalog_respects_explicit_artist(monkeypatch):
    import io
    import json

    from onyx.tools import media

    results = [{"trackName": "Flashing Lights", "artistName": artist}
               for artist in ("Cover Artist", "Cover Artist", "Kanye West")]
    monkeypatch.setattr("urllib.request.urlopen", lambda *args, **kwargs: io.StringIO(json.dumps({"results": results})))
    assert media.catalog_lookup("Flashing Lights by Kanye West", "us")["artistName"] == "Kanye West"
    assert media.catalog_lookup("Flashing Lights by Unknown Artist", "us") is None


def test_music_catalog_matches_collaborations_and_spoken_titles(monkeypatch):
    from onyx.tools import media

    tracks = (
        {"trackName": "Timeless", "artistName": "The Weeknd & Playboi Carti"},
        {"trackName": "São Paulo", "artistName": "The Weeknd & Anitta"},
        {"trackName": "ALL THE LOVE", "artistName": "Kanye West & Andre Troutman"},
        {"trackName": "SICKO MODE", "artistName": "Travis Scott"},
        {"trackName": "03' Bonnie & Clyde", "artistName": "JAŸ-Z & Beyoncé"},
    )
    monkeypatch.setattr(media, "_search_catalog", lambda *args: tracks)
    for query, expected in (
        ("Timeless by Playboy Carti", "Timeless"),
        ("Sao Paulo by weekend", "São Paulo"),
        ("All the Love by Kanye", "ALL THE LOVE"),
        ("Seco Mode by Travis Scott", "SICKO MODE"),
        ("Zero Three Bonnie and Clyde by Jay Z", "03' Bonnie & Clyde"),
        ("Bonnie and Clyde by J Z", "03' Bonnie & Clyde"),
    ):
        assert media.catalog_lookup(query, "in")["trackName"] == expected
    assert media.catalog_lookup("Father by Kanye West", "in") is None
    assert media.catalog_lookup("Wybin song", "in") is None


def test_music_expands_title_and_artist_search_before_giving_up(monkeypatch):
    from onyx.tools import media

    father = {"trackName": "FATHER", "artistName": "Kanye West & Travis Scott"}
    searches = []

    def lookup(country, term, filters, interval):
        searches.append((term, dict(filters)["limit"]))
        return (father,) if searches[-1] == ("father kanye west", 100) else ()

    monkeypatch.setattr(media, "_search_catalog", lookup)
    assert media.catalog_lookup("Father by Kanye West", "in") == father
    assert searches == [("father by kanye west", 10), ("father kanye west", 100)]


def test_music_distinguishes_a_requested_remix_from_the_original(monkeypatch):
    from onyx.tools import media

    original = {"trackName": "Water", "artistName": "Tyla"}
    remix = {"trackName": "Water (Remix)", "artistName": "Tyla & Travis Scott"}
    other = {"trackName": "Water (Remix)", "artistName": "Tyla & Marshmello"}
    tracks = (original, other, remix)
    monkeypatch.setattr(media, "_search_catalog", lambda *args: tracks)

    spoken = "Play Travis Scott version of Water by Tyla."
    assert steps(spoken, voice=True) == [
        ("play_song", {"query": "Travis Scott version of Water by Tyla"})]
    assert media.catalog_lookup("Water by Tyla", "in") == original
    assert media.catalog_lookup("Travis Scott's version of Water by Tyla", "in") == remix
    assert media.catalog_lookup("Water by Tyla and Travis Scott", "in") == remix
    assert media.catalog_lookup("Kanye West version of Water by Tyla", "in") is None


def test_music_retries_only_the_same_song_and_credit(monkeypatch):
    from onyx.tools import media

    single = {"trackName": "Father", "artistName": "Kanye West & Travis Scott", "artistId": 1, "trackId": 2}
    covers = (
        {**single, "artistName": "Another Artist", "trackId": 3, "trackViewUrl": "cover"},
        {**single, "trackId": 4, "trackViewUrl": "album"},
    )
    tried = []
    monkeypatch.setattr(media, "_catalog_rows", lambda *args, **kwargs: covers)
    monkeypatch.setattr(media, "_open_catalog_track", lambda hit: tried.append(hit["trackId"]) or hit["trackId"] == 4)
    assert media._play_catalog_track(single) == "Playing Father by Kanye West & Travis Scott in Apple Music."
    assert tried == [2, 4]


def test_catalog_uses_the_song_title_to_resolve_shortlisted_artists(monkeypatch):
    import io
    import json
    from urllib.parse import parse_qs, urlsplit

    from onyx.tools import media

    songs = [{"trackName": title, "artistName": artist} for title, artist in (
        ("Heartless", "Kanye West"), ("Heartless", "The Weeknd"), ("Other Song", "The Weakened"),
        ("Shared Title", "John Smith"), ("Shared Title", "Joan Smith"),
    )]

    def lookup(url, timeout):
        term = parse_qs(urlsplit(url).query)["term"][0]
        return io.StringIO(json.dumps({"results": songs if " by " not in term else []}))

    monkeypatch.setattr("urllib.request.urlopen", lookup)
    for spelling in ("the Weekend", "Week End", "the Weakened"):
        assert media.catalog_lookup(f"Heartless by {spelling}", "us")["artistName"] == "The Weeknd"
    assert media.catalog_lookup("Heartless by Kanye West", "us")["artistName"] == "Kanye West"
    assert media.catalog_lookup("Shared Title by Jon Smith", "us") is None


def test_song_followups_and_spoken_artist_correction():
    assert steps("Play another song by him.") == [("play_another_by_artist", {})]
    assert steps("Play Heartless by Kanye West, actually, by The Weeknd on Apple Music.") == [
        ("play_song", {"query": "Heartless by The Weeknd"})]
    correction = fastpath.parse("I meant The Weeknd.", context={"music_query": "Heartless by the Weakened"})
    assert correction.steps[0].args == {"query": "Heartless by The Weeknd"}
    assert fastpath.parse("I meant The Weeknd.") is None


@pytest.mark.parametrize("text", [
    "open the file I downloaded yesterday", "search for that error", "what is happening on my screen", "write an email to sam",
    "summarize this page", "find my resume", "who is the president", "open zzzyzzx", "tell me a joke",
    "search tom and jerry and open it in safari later",
])
def test_anything_it_does_not_fully_understand_goes_to_the_model(text):
    assert fastpath.parse(text) is None


def test_run_plan_uses_the_safety_pipeline_and_records_history():
    calls = []
    agent = Agent(ScriptedLLM(["unused"]), load_all(),
                  mocks={"open_url": lambda url, browser="": calls.append((url, browser)) or f"Opened {url}."})
    plan = fastpath.parse("open brave and search up avengers trailer in youtube")
    events = []
    r = agent.run_plan("open brave and search up avengers trailer in youtube", plan,
                       on_event=lambda k, d: events.append(k))
    assert calls == [("https://www.youtube.com/results?search_query=avengers+trailer", "Brave Browser")]
    assert r.text == "Searching YouTube for avengers trailer in Brave."
    assert events == ["tool_start", "tool_end"] and r.steps == 0 and r.llm == []
    # The turn is in the conversation, so the model sees it on a follow-up.
    hist = agent.history
    assert hist[0]["role"] == "user" and "open_url" in hist[1]["content"] and hist[-1]["content"] == r.text


def test_run_plan_reports_failures_plainly():
    def boom(action):
        raise MacError("Neither Spotify nor Music is running. Open one first.")

    agent = Agent(ScriptedLLM(["unused"]), load_all(), mocks={"control_music": boom})
    r = agent.run_plan("next song", fastpath.parse("next song"))
    assert r.text == "Neither Spotify nor Music is running. Open one first."
    assert r.calls[0].ok is False


def test_built_in_actions_answer_directly():
    r = Agent(ScriptedLLM(["unused"]), load_all()).run_plan("what time is it", fastpath.parse("what time is it"))
    assert r.text.startswith("It's ") and ("AM" in r.text or "PM" in r.text)


def test_not_handled_hands_over_to_the_model(monkeypatch):
    monkeypatch.setattr("onyx.tools.web.front_tab", lambda: ("Safari", "https://example.com"))
    agent = Agent(ScriptedLLM(["unused"]), load_all())
    with pytest.raises(fastpath.NotHandled):
        agent.run_plan("play the first video", fastpath.parse("play the first video"))


def test_first_video_on_a_youtube_results_page(monkeypatch):
    nav = []
    monkeypatch.setattr("onyx.tools.web.front_tab",
                        lambda: ("Brave Browser", "https://www.youtube.com/results?search_query=avengers+doomsday+trailer"))
    monkeypatch.setattr("onyx.tools.web.youtube_results", lambda q, limit=5: [f"https://www.youtube.com/watch?v=v{i}" for i in range(limit)])
    monkeypatch.setattr("onyx.tools.web.navigate_tab", lambda app, url: nav.append((app, url)))
    r = Agent(ScriptedLLM(["unused"]), load_all()).run_plan("now play the first video", fastpath.parse("Okay, now can you play the first video?"))
    assert nav == [("Brave Browser", "https://www.youtube.com/watch?v=v0")]
    assert r.text == "Playing the first video."


def test_parsing_is_fast():
    import time

    t = time.perf_counter()
    for _ in range(200):
        fastpath.parse("open brave and search up avengers doomsday trailer in youtube")
    assert (time.perf_counter() - t) / 200 < 0.005  # well under 5 ms each


@pytest.mark.parametrize("text,expected", [
    # Phrasings heard in real use
    ("Open Breve Browser and search on YouTube the new Avengers Doomsday trailer.",
     [("open_url", {"url": "https://www.youtube.com/results?search_query=the+new+Avengers+Doomsday+trailer", "browser": "Brave Browser"})]),
    ("On YouTube, search the new Avengers Doomsday trailer.",
     [("open_url", {"url": "https://www.youtube.com/results?search_query=the+new+Avengers+Doomsday+trailer"})]),
    ("search the new avengers trailer on U2", [("open_url", {"url": "https://www.youtube.com/results?search_query=the+new+avengers+trailer"})]),
    ("Open YouTube on Browser.", [("open_url", {"url": "youtube"})]),
    ("on brave, search ramen near me", [("search_web", {"query": "ramen near me", "browser": "Brave Browser"})]),
])
def test_real_world_phrasings(text, expected):
    assert steps(text, voice=True) == expected


def test_first_video_from_a_web_search_uses_that_query_on_youtube(monkeypatch):
    nav, asked = [], []
    monkeypatch.setattr("onyx.tools.web.front_tab",
                        lambda: ("Brave Browser", "https://search.brave.com/search?q=avengers+doomsday+trailer&source=web"))
    monkeypatch.setattr("onyx.tools.web.youtube_results",
                        lambda q, limit=5: asked.append(q) or [f"https://www.youtube.com/watch?v=v{i}" for i in range(limit)])
    monkeypatch.setattr("onyx.tools.web.navigate_tab", lambda app, url: nav.append((app, url)))
    Agent(ScriptedLLM(["unused"]), load_all()).run_plan("play the first video", fastpath.parse("play the first video"))
    assert asked == ["avengers doomsday trailer"] and nav == [("Brave Browser", "https://www.youtube.com/watch?v=v0")]


@pytest.mark.parametrize("text,tool,level", [
    ("set brightness to 70%", "set_brightness", 70), ("max out the brightness", "set_brightness", 100),
    ("full brightness", "set_brightness", 100), ("increase the volume to max", "set_volume", 100),
    ("turn the volume all the way down", "set_volume", 0), ("set the volume to half", "set_volume", 50),
])
def test_absolute_volume_and_brightness(text, tool, level):
    p = fastpath.parse(text)
    s = p.steps[0]
    assert s.tool == tool and s.prepare({}) == {"level": level}


@pytest.mark.parametrize("text,setting,steps", [
    ("increase the brightness by 2 units", "brightness", 2), ("brightness up by 2", "brightness", 2),
    ("decrease brightness by 3 steps", "brightness", -3), ("dim the screen", "brightness", -2),
    ("a bit darker", "brightness", -1), ("increase the volume by 2 units", "volume", 2),
    ("turn the volume up by 3", "volume", 3), ("louder", "volume", 2), ("a bit quieter", "volume", -1),
])
def test_relative_steps_are_keyboard_units(text, setting, steps, monkeypatch):
    # one unit = one brightness/volume key press = 1/16 of the range
    monkeypatch.setattr("onyx.tools.display.brightness", lambda: 50)
    monkeypatch.setattr("onyx.tools.system._volume", lambda: 50)
    p = fastpath.parse(text)
    assert p.context["setting"] == setting
    assert p.steps[0].prepare({}) == {"level": round(50 + steps * 100 / 16)}


def test_follow_ups_use_what_was_adjusted_last(monkeypatch):
    monkeypatch.setattr("onyx.tools.display.brightness", lambda: 50)
    ctx = {"setting": "brightness", "steps": 2}
    assert fastpath.parse("increase it to max", context=ctx).steps[0].tool == "set_brightness"
    assert fastpath.parse("max it out", context=ctx).steps[0].prepare({}) == {"level": 100}
    assert fastpath.parse("a bit more", context=ctx).steps[0].prepare({}) == {"level": round(50 + 100 / 16)}
    assert fastpath.parse("turn it down", context=ctx).steps[0].prepare({}) == {"level": round(50 - 200 / 16)}
    assert fastpath.parse("max it out").steps[0].tool == "set_volume"  # no context: "it" is the volume


def test_a_bit_more_after_an_exact_level(monkeypatch):
    monkeypatch.setattr("onyx.tools.display.brightness", lambda: 40)
    p = fastpath.parse("set brightness to 40")
    ctx = {"setting": p.context["setting"], "steps": p.context.get("steps")}  # what the server keeps
    assert ctx == {"setting": "brightness", "steps": None}
    assert fastpath.parse("a bit more.", context=ctx).steps[0].prepare({}) == {"level": round(40 + 100 / 16)}
    assert fastpath.parse("A bit more than that.", context=ctx).steps[0].prepare({}) == {"level": 46}
    assert fastpath.parse("A little less than that.", context=ctx).steps[0].prepare({}) == {"level": 34}
    assert fastpath.parse("A bit more than that.") is None
    assert fastpath.parse("less", context=ctx).steps[0].prepare({}) == {"level": round(40 - 100 / 16)}


@pytest.mark.parametrize("text,args", [
    ("play Blinding Lights on Apple Music", {"query": "Blinding Lights"}),
    ("play kesariya by arijit singh", {"query": "kesariya by arijit singh"}),
    ("open apple music and play shape of you", {"query": "shape of you"}),
])
def test_play_a_song(text, args, monkeypatch):
    INSTALLED["music"] = "Music"
    assert steps(text) == [("play_song", args)]


@pytest.mark.parametrize("text,tool,args", [
    ("set an alarm for 7am", "set_alarm", {"time": "7am"}),
    ("set alarm at 6:30 pm for gym", "set_alarm", {"time": "6:30 pm", "label": "Gym"}),
    ("wake me up at 6", "set_alarm", {"time": "at 6"}),
    ("set an alarm in 20 minutes", "set_alarm", {"time": "in 20 minutes"}),
    ("cancel my alarms", "cancel_alarms", {}),
    ("what alarms do i have", "list_alarms", {}),
    ("what's playing", "now_playing", {}),
])
def test_alarms_and_now_playing(text, tool, args):
    assert steps(text) == [(tool, args)]


def test_bare_stop_means_the_alarm_only_while_one_rings(monkeypatch):
    from onyx.tools.alarms import ALARMS

    monkeypatch.setattr(ALARMS, "ringing", None)
    assert steps("stop") == [("control_music", {"action": "pause"})]
    monkeypatch.setattr(ALARMS, "ringing", "a1")
    for text in ("stop", "okay stop", "turn it off"):
        assert fastpath.parse(text).steps[0].label == "alarm"


def test_play_it_and_first_video_are_not_songs():
    assert fastpath.parse("play it") is None
    assert fastpath.parse("play the first video").steps[0].label == "youtube"
