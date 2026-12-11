import copy
import json
import random
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.services.story import (
    BEAT_COUNT,
    BEAT_ROLES,
    CHANNEL_HANDLE,
    TEMPLATES,
    StoryScenario,
    build_props,
    build_timeline,
    image_style,
    niche_for_day,
    parse_json_object,
    pick_track,
    should_run_today,
    spread_words,
    template_for,
)

MOTIONS = ["zoom_in", "pan_left", "zoom_out", "pan_right"]


def make_valid() -> dict:
    ratio = round(1.0 / BEAT_COUNT, 4)
    beats = []
    for i, role in enumerate(BEAT_ROLES):
        beats.append(
            {
                "role": role,
                "duration_ratio": ratio,
                "image_prompt": f"a vertical frame number {i + 1}, cat near a giant shadow behind a curtain",
                "on_screen_text": f"beat line {i + 1}",
                "motion": MOTIONS[i % 4],
            }
        )
    return {"title": "Night Visit", "template_id": "night_visit", "hook_text": "something moved at 3 am", "beats": beats}


def test_eight_beats_is_the_contract():
    assert BEAT_COUNT == 8
    assert len(BEAT_ROLES) == 8
    s = StoryScenario.model_validate(make_valid())
    assert len(s.beats) == 8


def test_valid_scenario_uppercases_hook():
    assert StoryScenario.model_validate(make_valid()).hook_text == "SOMETHING MOVED AT 3 AM"


def test_four_beat_scenario_rejected():
    bad = make_valid()
    bad["beats"] = bad["beats"][:4]
    with pytest.raises(ValidationError):
        StoryScenario.model_validate(bad)


def test_wrong_role_order_rejected():
    bad = make_valid()
    bad["beats"][1], bad["beats"][4] = bad["beats"][4], bad["beats"][1]
    with pytest.raises(ValidationError):
        StoryScenario.model_validate(bad)


def test_ratios_must_sum_to_one():
    bad = make_valid()
    bad["beats"][0]["duration_ratio"] = 0.2
    with pytest.raises(ValidationError):
        StoryScenario.model_validate(bad)


def test_hook_longer_than_six_words_rejected():
    bad = make_valid()
    bad["hook_text"] = "one two three four five six seven"
    with pytest.raises(ValidationError):
        StoryScenario.model_validate(bad)


def test_parse_json_handles_fences_and_prose():
    raw = "Here you go:\n```json\n" + json.dumps(make_valid()) + "\n```\nEnjoy!"
    assert parse_json_object(raw)["title"] == "Night Visit"
    assert parse_json_object('noise {"a": 1} tail')["a"] == 1


def test_parse_json_does_not_mangle_strings_with_commas():
    assert parse_json_object('{"text": "red, }tricky", "ok": true}')["text"] == "red, }tricky"


def test_timeline_covers_total_exactly():
    s = StoryScenario.model_validate(make_valid())
    spans = build_timeline(s.beats, 28.0)
    assert len(spans) == 8
    assert spans[0][0] == 0.0
    assert spans[-1][1] == pytest.approx(28.0)
    for (_, b), (c, _) in zip(spans, spans[1:]):
        assert b == c


def test_each_beat_is_short_enough_for_fast_cuts():
    s = StoryScenario.model_validate(make_valid())
    spans = build_timeline(s.beats, 28.0)
    assert all(b - a <= 4.0 for a, b in spans)


def test_image_style_contains_channel_palette():
    style = image_style("animals")
    assert "#0B1020" in style and "#FDE047" in style and "#38BDF8" in style
    assert "no text" in style
    assert "#160D1C" in image_style("girls")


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


def test_template_matches_niche():
    rng = random.Random(1)
    assert template_for("girls", None, rng) in TEMPLATES["girls"]
    with pytest.raises(ValueError):
        template_for("girls", "night_visit", rng)


def test_every_template_has_mood_and_niche_has_handle():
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
    s = StoryScenario.model_validate(make_valid())
    imgs = [tmp_path / f"b{i}.png" for i in range(8)]
    music = tmp_path / "m.mp3"
    props = build_props(s, "animals", "tense", imgs, music, 28.0)
    assert props["handle"] == "@miso.afterdark"
    assert props["accentHex"] == "#38BDF8"
    assert len(props["scenes"]) == 8
    assert props["scenes"][0]["motionPreset"] == "zoom_in"
    assert props["audioUrl"] == str(music)
    assert props["words"][0]["startSec"] == 0.0
    assert props["durationSec"] == 28.0
