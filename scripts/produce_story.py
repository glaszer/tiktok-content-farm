"""Story video: template -> 4-beat scenario -> FLUX frames -> music -> Remotion StoryVideo9x16.

Usage:
  python scripts/produce_story.py [niche|auto] [template_id|auto] [--force]

Scheduled runs use niche=auto and publish one video every two days (see should_run_today).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from backend.config import get_settings
from backend.database.migrate import apply_migrations
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from backend.services.story_qa import qa_report
from backend.services.story import (
    BEAT_COUNT,
    BEAT_ROLES,
    MAX_RATIO,
    MIN_RATIO,
    StoryScenario,
    image_style,
    build_props,
    niche_for_day,
    parse_json_object,
    pick_track,
    should_run_today,
    template_for,
)
from providers.base import ImageGenerationRequest, ProviderError, TextGenerationRequest
from providers.image.cloudflare_ai import CloudflareWorkersAIProvider
from providers.router import ModelRouter
from providers.triklz27.client import Triklz27Client

ROOT = Path(__file__).resolve().parent.parent
REMOTION_DIR = ROOT / "video-engine" / "remotion"
MUSIC_ROOT = ROOT / "assets" / "music"
TARGET_SEC = 28.0
SCENARIO_MODEL = "claude-haiku-4-5"
IMAGE_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"

Renderer = Callable[[Path, Path, Path], None]


def scenario_prompt(niche: str, template: dict[str, str]) -> str:
    roles = ", ".join(BEAT_ROLES)
    return f"""Write a {BEAT_COUNT}-beat vertical short story (about {TARGET_SEC:.0f} seconds) for a TikTok channel.

Template: {template['id']}
Story idea: {template['idea']}
Mood: {template['mood']}

Rules:
- Fictional characters only. Adults only. No real people, no celebrities, no minors.
- Animals are never hurt or frightened for real; tension is playful or mysterious.
- Exactly {BEAT_COUNT} beats, roles in this order: {roles}.
- Beat 1 (hook) must be the most tense or curious frame: a visual question, mid-action. No establishing shot, no intro.
- Beat {BEAT_COUNT} (payoff) echoes the hook, so the ending makes viewers rewatch.
- Change the camera move often: vary motion across beats, do not repeat the same move twice in a row.
- duration_ratio values must sum to 1.0, each between {MIN_RATIO} and {MAX_RATIO}.
- hook_text: at most 6 words.
- on_screen_text: at most 6 words per beat, plain language, no emojis.
- image_prompt: one concrete vertical frame (subject, action, setting, light), 20-60 words. Visual style is added automatically.
- motion: one of zoom_in, zoom_out, pan_left, pan_right.

Return ONLY one JSON object:
{{
  "title": "...",
  "template_id": "{template['id']}",
  "hook_text": "...",
  "beats": [
    {{"role": "hook", "duration_ratio": 0.12, "image_prompt": "...", "on_screen_text": "...", "motion": "zoom_in"}}
  ]
}}
Repeat the beat object for every beat, following the role order above. Niche: {niche}."""


async def generate_scenario(router: ModelRouter, niche: str, template: dict[str, str], attempts: int = 3) -> StoryScenario:
    prompt = scenario_prompt(niche, template)
    last_err = ""
    for attempt in range(1, attempts + 1):
        note = f"\n\nYour previous answer was rejected: {last_err}. Fix it and return the full JSON." if last_err else ""
        resp = await router.run_text(
            TextGenerationRequest(
                prompt=prompt + note,
                system_prompt="You write short, safe, viral vertical video scripts. Output ONLY one valid JSON object.",
                model=SCENARIO_MODEL,
                max_tokens=2600,
                temperature=0.7 if attempt == 1 else 0.4,
            ),
            scope=niche,  # type: ignore[arg-type]
        )
        try:
            return StoryScenario.model_validate(parse_json_object(resp.text))
        except Exception as err:  # JSON or schema error: feed it back and retry
            last_err = str(err)[:300]
            print(f"  [scenario retry {attempt}/{attempts}] {last_err}")
    raise RuntimeError(f"Scenario failed after {attempts} attempts: {last_err}")


async def generate_frame(router: ModelRouter, niche: str, beat_prompt: str, job: Path, idx: int) -> Path:
    prompts = [f"{beat_prompt}, {image_style(niche)}", f"{beat_prompt}, soft natural light, photorealistic"]
    last: Exception | None = None
    for attempt, text in enumerate(prompts, start=1):
        try:
            resp = await router.run_image(
                ImageGenerationRequest(prompt=text, width=768, height=1344, model=IMAGE_MODEL),
                scope=niche,  # type: ignore[arg-type]
            )
            ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}.get(resp.mime_type, "png")
            path = job / f"beat_{idx + 1}.{ext}"
            path.write_bytes(resp.image_bytes)
            print(f"  beat_{idx + 1}.{ext} via {resp.provider}")
            return path
        except ProviderError as err:
            last = err
            print(f"  [image retry {attempt}/{len(prompts)}] {err}")
    raise RuntimeError(f"Frame {idx + 1} failed: {last}")


def run_remotion(props_path: Path, out_path: Path, storage_root: Path) -> None:
    env = {**os.environ, "STORAGE_ROOT": str(storage_root)}
    subprocess.run(
        ["node", "render.mjs", "--comp", "StoryVideo9x16", "--props", str(props_path), "--out", str(out_path)],
        cwd=REMOTION_DIR,
        env=env,
        check=True,
    )


async def produce(
    niche: str,
    template_id: str | None,
    router: ModelRouter,
    storage_root: Path,
    render: Renderer,
    rng: random.Random,
    music_root: Path = MUSIC_ROOT,
) -> Path:
    template = template_for(niche, template_id, rng)
    mood = template["mood"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    job = storage_root / "jobs" / f"story_{niche}_{stamp}"
    job.mkdir(parents=True, exist_ok=True)

    print(f"[1/4] Scenario: {template['id']} ({mood})")
    scenario = await generate_scenario(router, niche, template)
    (job / "scenario.json").write_text(scenario.model_dump_json(indent=2), encoding="utf-8")

    print("[2/4] Frames (FLUX, no character reference)")
    images = [await generate_frame(router, niche, b.image_prompt, job, i) for i, b in enumerate(scenario.beats)]

    print("[3/4] Music (open-license library)")
    track = pick_track(music_root, mood, rng)
    music_path = job / f"music{track.suffix.lower()}"
    shutil.copy2(track, music_path)

    print("[4/4] Remotion render")
    props = build_props(scenario, niche, mood, images, music_path, TARGET_SEC)
    props_path = job / "props.json"
    props_path.write_text(json.dumps(props, indent=2, ensure_ascii=False), encoding="utf-8")
    renders = storage_root / "renders"
    renders.mkdir(parents=True, exist_ok=True)
    final = renders / f"story_{niche}_{template['id']}_{stamp}.mp4"
    render(props_path, final, storage_root)

    print("[QA] motion check (report only until the threshold is calibrated)")
    qa = qa_report(final)
    if not qa["passed"]:
        print(f"  WARNING: {len(qa['freezes'])} still stretch(es), max {qa['max_freeze_sec']} s")
    manifest = {
        "qa": qa,
        "niche": niche,
        "template_id": template["id"],
        "mood": mood,
        "music": track.name,
        "output": str(final),
        "created_utc": stamp,
    }
    (job / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"SUCCESS: {final}")
    return final


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("niche", nargs="?", default="auto", choices=["girls", "animals", "auto"])
    parser.add_argument("template", nargs="?", default="auto")
    parser.add_argument("--force", action="store_true", help="ignore the every-two-days schedule")
    args = parser.parse_args()

    today = datetime.now(timezone.utc).date().toordinal()
    if args.niche == "auto" and not args.force and not should_run_today(today):
        print("Schedule: not a publishing day (every two days). Skipping.")
        return 0
    niche = niche_for_day(today) if args.niche == "auto" else args.niche
    template_id = None if args.template == "auto" else args.template

    storage_root = Path(os.getenv("STORAGE_ROOT", ROOT / "local_storage")).resolve()
    settings = get_settings()
    if not settings.triklz27_api_key or not settings.cf_account_id or not settings.cf_api_token:
        print("ERROR: TRIKLZ27_API_KEY, CF_ACCOUNT_ID and CF_API_TOKEN are required.")
        return 1

    pool = await create_db_pool(settings.database_url)
    await apply_migrations(pool)
    try:
        router = ModelRouter(
            budget=BudgetController(pool, settings),
            text_providers=[Triklz27Client(settings.triklz27_api_key, settings.triklz27_base_url)],
            image_providers=[CloudflareWorkersAIProvider(settings.cf_account_id, settings.cf_api_token)],
            tts_providers=[],
        )
        await produce(niche, template_id, router, storage_root, run_remotion, random.Random())
        return 0
    finally:
        await pool.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
