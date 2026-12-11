import json
import random
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.services.story import (
    CHANNEL_HANDLE,
    TEMPLATES,
    StoryScenario,
    build_props,
    build_timeline,
    niche_for_day,
    parse_json_object,
    pick_track,
    should_run_today,
    spread_words,
    template_for,
)

VALID = {
    "title": "Night Visit",
    "template_id": "night_visit",
    "hook_text": "something moved at 3 am",
    "beats": [
        {"role": "hook", "duration_ratio": 0.25, "image_prompt": "a giant shadow rises behind a midnight blue curtain, cat freezing", "on_screen_text": "Something huge behind the curtain", "motion": "zoom_in"},
        {"role": "setup", "duration_ratio": 0.25, "image_prompt": "the cat leans forward, eyes wide, amber lamp light on the floor", "on_screen_text": "Time to investigate", "motion": "pan_left"},
        {"role": "twist", "duration_ratio": 0.25, "image_prompt": "the cat pounces, the giant turns out to be a flat cardboard cutout", "on_screen_text": "It was cardboard all along", "motion": "zoom_out"},
        {"role": "payoff", "duration_ratio": 0.25, "image_prompt": "the cat sits proudly beside the cutout as a tiny night guard", "on_screen_text": "Dignity restored", "motion": "pan_right"},
    ],
}


def test_valid_scenario_parses_and_uppercases_hook():
    s = StoryScenario.model_validate(VALID)
    assert s.hook_text == "SOMETHING MOVED AT 3 AM"


def test_wrong_beat_order_rejected():
    bad = json.loads(json.dumps(VALID))
    bad["beats"][1], bad["beats"][2] = bad["beats"][2], bad["beats"][1]
    with pytest.raises(ValidationError):
        StoryScenario.model_validate(bad)


def test_ratios_must_sum_to_one():
    bad = json.loads(json.dumps(VALID))
    bad["beats"][0]["duration_ratio"] = 0.45
    with pytest.raises(ValidationError):
        StoryScenario.model_validate(bad)


def test_hook_longer_than_six_words_rejected():
    bad = json.loads(json.dumps(VALID))
    bad["hook_text"] = "one two three four five six seven"
    with pytest.raises(ValidationError):
        StoryScenario.model_validate(bad)


def test_parse_json_handles_fences_and_prose():
    raw = "Here you go:\n```json\n" + json.dumps(VALID) + "\n```\nEnjoy!"
    assert parse_json_object(raw)["title"] == "Night Visit"
    assert parse_json_object('noise {"a": 1} tail')["a"] == 1


def test_parse_json_does_not_mangle_strings_with_commas():
    raw = '{"text": "red, }tricky", "ok": true}'
    assert parse_json_object(raw)["text"] == "red, }tricky"


def test_timeline_covers_total_exactly():
    s = StoryScenario.model_validate(VALID)
    spans = build_timeline(s.beats, 28.0)
    assert spans[0][0] == 0.0
    assert spans[-1][1] == pytest.approx(28.0)
    for (a, b), (c, _) in zip(spans, spans[1:]):
        assert b == c


def test_spread_words_stays_inside_window():
    words = spread_words("one two three", 3.0, 6.5)
    assert [w["text"] for w in words] == ["one", "two", "three"]
    assert words[0]["startSec"] == 3.0
    assert all(3.0 <= w["startSec"] < w["endSec"] <= 6.5 for w in words)


def test_schedule_every_two_days():
    days = [date(2026, 12, d).toordinal() for d in range(1, 9)]
    run = [d for d in days if should_run_today(d)]
    assert len(run) == 4
    assert all(b - a == 2 for a, b in zip(run, run[1:]))


def test_auto_niche_alternates_between_publish_days():
    today = date(2026, 12, 1).toordinal()
    publish = [d for d in range(today, today + 10) if should_run_today(d)]
    niches = [niche_for_day(d) for d in publish]
    assert set(niches) == {"animals", "girls"}
    assert all(a != b for a, b in zip(niches, niches[1:]))


def test_template_matches_niche_and_mood():
    rng = random.Random(1)
    t = template_for("girls", None, rng)
    assert t in TEMPLATES["girls"]
    with pytest.raises(ValueError):
        template_for("girls", "night_visit", rng)  # animals template


def test_every_template_has_a_mood_and_each_niche_has_handle():
    for niche, items in TEMPLATES.items():
        assert niche in CHANNEL_HANDLE
        assert len(items) >= 5
        assert all(t["mood"] in {"tense", "warm", "playful", "dreamy", "comic"} for t in items)


def test_pick_track_fails_loudly_without_music(tmp_path: Path):
    (tmp_path / "tense").mkdir()
    with pytest.raises(FileNotFoundError, match="LICENSES.md"):
        pick_track(tmp_path, "tense", random.Random(0))


def test_pick_track_returns_audio_file(tmp_path: Path):
    (tmp_path / "warm").mkdir()
    (tmp_path / "warm" / "a.mp3").write_bytes(b"x")
    (tmp_path / "warm" / "notes.txt").write_text("skip me")
    assert pick_track(tmp_path, "warm", random.Random(0)).name == "a.mp3"


def test_props_shape_matches_remotion_contract(tmp_path: Path):
    s = StoryScenario.model_validate(VALID)
    imgs = [tmp_path / f"b{i}.png" for i in range(4)]
    music = tmp_path / "m.mp3"
    props = build_props(s, "animals", "tense", imgs, music, 28.0)
    assert props["handle"] == "@miso.afterdark"
    assert props["accentHex"] == "#38BDF8"
    assert len(props["scenes"]) == 4
    assert props["scenes"][0]["motionPreset"] == "zoom_in"
    assert props["audioUrl"] == str(music)
    assert props["words"][0]["startSec"] == 0.0
    assert props["durationSec"] == 28.0
