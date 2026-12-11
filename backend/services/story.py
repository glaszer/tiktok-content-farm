"""Story pipeline core: scenario schema, timing, captions, music selection, schedule.

Pure logic only (no network, no DB) so it can be unit-tested locally.
"""
from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Niche = Literal["girls", "animals"]
Mood = Literal["tense", "warm", "playful", "dreamy", "comic"]
Motion = Literal["zoom_in", "zoom_out", "pan_left", "pan_right"]

# Фиксированный визуальный хвост: одна оптика и палитра на весь канал,
# чтобы разные сюжеты выглядели как один канал.
NICHE_STYLE: dict[str, str] = {
    "girls": (
        "photorealistic vertical photo, 35mm lens, shallow depth of field, cinematic color grading, "
        "adult woman in her twenties, fictional character, no text, no watermark"
    ),
    "animals": (
        "photorealistic vertical photo, 35mm lens, shallow depth of field, cinematic color grading, "
        "domestic cat, expressive eyes, no text, no watermark"
    ),
}

CHANNEL_HANDLE: dict[str, str] = {"girls": "@elena.velvet", "animals": "@miso.afterdark"}

MOOD_ACCENT: dict[str, str] = {
    "tense": "#38BDF8",
    "warm": "#FDE68A",
    "playful": "#34D399",
    "dreamy": "#C4B5FD",
    "comic": "#FDE047",
}

# Шаблоны сюжетов: каждый привязан к своему настроению.
TEMPLATES: dict[str, list[dict[str, str]]] = {
    "girls": [
        {"id": "mini_detective", "mood": "tense", "idea": "She finds a strange object at home; the simple explanation reframes the first shots."},
        {"id": "before_after", "mood": "playful", "idea": "Chaotic morning becomes a small, self-made surprise by the end."},
        {"id": "unexpected_meeting", "mood": "dreamy", "idea": "She thinks she is late for the wrong place; she was expected somewhere else."},
        {"id": "domestic_twist", "mood": "warm", "idea": "Routine coffee and a letter or call flips the day into something warm."},
        {"id": "self_challenge", "mood": "comic", "idea": "She attempts something hard; it goes wrong and turns out better than planned."},
    ],
    "animals": [
        {"id": "night_visit", "mood": "tense", "idea": "A cat freezes at a giant shadow; it is a harmless cardboard prop left by a roommate."},
        {"id": "gift_reaction", "mood": "playful", "idea": "A cat receives an odd gift and reacts with exaggerated drama."},
        {"id": "who_is_boss", "mood": "comic", "idea": "Two pets share one frame; the ending reveals who planned everything."},
        {"id": "reunion", "mood": "warm", "idea": "After a short separation, a tender reunion at the window."},
        {"id": "dream_sequence", "mood": "dreamy", "idea": "A dozing cat drifts through a soft, surreal night and wakes up at home."},
    ],
}


class Beat(BaseModel):
    role: Literal["hook", "setup", "twist", "payoff"]
    duration_ratio: float = Field(ge=0.15, le=0.45)
    image_prompt: str = Field(min_length=20, max_length=400)
    on_screen_text: str = Field(min_length=3, max_length=120)
    motion: Motion = "zoom_in"


class StoryScenario(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    template_id: str
    hook_text: str = Field(min_length=3, max_length=60)
    beats: list[Beat] = Field(min_length=4, max_length=4)

    @field_validator("hook_text")
    @classmethod
    def hook_short(cls, v: str) -> str:
        if len(v.split()) > 6:
            raise ValueError("hook_text must be at most 6 words")
        return v.upper()

    @field_validator("beats")
    @classmethod
    def roles_in_order(cls, beats: list[Beat]) -> list[Beat]:
        expected = ["hook", "setup", "twist", "payoff"]
        if [b.role for b in beats] != expected:
            raise ValueError(f"beat roles must be {expected}")
        total = sum(b.duration_ratio for b in beats)
        if not 0.95 <= total <= 1.05:
            raise ValueError(f"duration_ratio must sum to ~1.0, got {total:.2f}")
        return beats


def parse_json_object(raw: str) -> dict[str, Any]:
    """Достаёт первый JSON-объект из ответа модели. Без правки запятых regex-ом."""
    text = (raw or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end == -1:
            raise ValueError("no JSON object in model response")
        text = text[start : end + 1]
    return json.loads(text, strict=False)


def build_timeline(beats: list[Beat], total_sec: float) -> list[tuple[float, float]]:
    """Старт и конец каждого бита. Последний бит забирает остаток, чтобы сумма совпала."""
    spans: list[tuple[float, float]] = []
    cursor = 0.0
    for i, beat in enumerate(beats):
        length = total_sec - cursor if i == len(beats) - 1 else round(total_sec * beat.duration_ratio, 3)
        spans.append((round(cursor, 3), round(cursor + length, 3)))
        cursor += length
    return spans


def spread_words(text: str, start: float, end: float, gap: float = 0.12) -> list[dict[str, float | str]]:
    """Равномерно распределяет слова текста по отрезку. Субтитры без озвучки."""
    words = text.strip().split()
    if not words:
        return []
    usable = max(0.2, (end - start) - gap)
    step = usable / len(words)
    return [
        {"text": w, "startSec": round(start + i * step, 3), "endSec": round(start + (i + 1) * step, 3)}
        for i, w in enumerate(words)
    ]


def pick_track(music_root: Path, mood: str, rng: random.Random) -> Path:
    """Случайный трек из assets/music/<mood>/. Без треков — понятная ошибка, а не тихое видео."""
    folder = music_root / mood
    tracks = sorted(p for p in folder.glob("*") if p.suffix.lower() in {".mp3", ".wav", ".ogg", ".m4a"})
    if not tracks:
        raise FileNotFoundError(
            f"No music for mood '{mood}' in {folder}. Add 2-3 licensed tracks and list them in LICENSES.md."
        )
    return rng.choice(tracks)


def should_run_today(ordinal_day: int) -> bool:
    """Каждые два дня: ordinal_day — это целое число дней от эпохи (date.toordinal())."""
    return ordinal_day % 2 == 0


def niche_for_day(ordinal_day: int) -> Niche:
    """При niche=auto дни чередуются: animals и girls по очереди, каждые два дня."""
    return "animals" if ordinal_day % 4 == 0 else "girls"


def template_for(niche: str, template_id: str | None, rng: random.Random) -> dict[str, str]:
    options = TEMPLATES[niche]
    if template_id:
        match = next((t for t in options if t["id"] == template_id), None)
        if match is None:
            raise ValueError(f"unknown template '{template_id}' for niche '{niche}'")
        return match
    return rng.choice(options)


def build_props(
    scenario: StoryScenario,
    niche: str,
    mood: str,
    image_paths: list[Path],
    music_path: Path,
    total_sec: float,
) -> dict[str, Any]:
    spans = build_timeline(scenario.beats, total_sec)
    scenes, words = [], []
    for idx, (beat, (start, end), img) in enumerate(zip(scenario.beats, spans, image_paths)):
        scenes.append(
            {
                "sceneId": f"beat-{idx + 1}",
                "imageUrl": str(img),
                "durationSec": round(end - start, 3),
                "motionPreset": beat.motion,
            }
        )
        words.extend(spread_words(beat.on_screen_text, start, end))
    return {
        "hookText": scenario.hook_text,
        "handle": CHANNEL_HANDLE[niche],
        "accentHex": MOOD_ACCENT[mood],
        "mood": mood,
        "niche": niche,
        "durationSec": round(total_sec, 3),
        "scenes": scenes,
        "words": words,
        "audioUrl": str(music_path),
    }
