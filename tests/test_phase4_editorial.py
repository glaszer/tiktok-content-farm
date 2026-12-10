import json
import os
import httpx
import pytest

from backend.config import AppSettings
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from backend.services.editorial import (
    EditorialEngine,
    ScoreBreakdown,
    classify_idea_score,
    compute_dedup_hash,
)
from providers.router import ModelRouter
from providers.triklz27.client import Triklz27Client


def test_idea_scoring_and_dedup():
    low = ScoreBreakdown(
        hook_potential=10, emotional_appeal=8, originality=7,
        watch_potential=8, replay_potential=5, share_potential=4,
        story_clarity=6, production_cost=3,
    )
    assert low.total == 51
    assert classify_idea_score(low.total) == "rejected"

    high = ScoreBreakdown(
        hook_potential=18, emotional_appeal=13, originality=12,
        watch_potential=13, replay_potential=8, share_potential=8,
        story_clarity=9, production_cost=4,
    )
    assert high.total == 85
    assert classify_idea_score(high.total) == "priority"

    assert compute_dedup_hash("animals", "Cat  vs  Laser", "A cat") == compute_dedup_hash("animals", "cat vs laser", "a  cat")


@pytest.mark.asyncio
async def test_script_engine_parses_strict_json():
    dsn = os.getenv("DATABASE_URL", "postgresql://spud:spud_local_pass@localhost:5432/tiktok_farm")
    pool = await create_db_pool(dsn)
    try:
        budget = BudgetController(pool, AppSettings(allow_paid_requests=False))
        mock_json = {
            "niche": "animals",
            "format": "CuteFunnyMoment",
            "title": "Miso vs Laser",
            "hook": "He thought he caught it.",
            "alt_hooks": ["Cat discovers magic dot", "Wait for the ending"],
            "duration_seconds": 12,
            "scenes": [
                {
                    "scene_id": "s1", "start_time": 0, "end_time": 4,
                    "visual_description": "Cat staring", "character_reference": "Miso",
                    "camera_movement": "zoom_in", "action": "stares",
                    "lighting": "warm", "environment": "room",
                    "image_prompt": "tabby cat staring at floor", "video_prompt": "slow zoom",
                    "audio_instructions": "hum", "transition": "cut",
                    "spoken_line": "Miso spotted something weird.",
                },
                {
                    "scene_id": "s2", "start_time": 4, "end_time": 8,
                    "visual_description": "Cat pounces", "character_reference": "Miso",
                    "camera_movement": "pan_left", "action": "jumps",
                    "lighting": "warm", "environment": "room",
                    "image_prompt": "tabby cat mid jump", "video_prompt": "fast pan",
                    "audio_instructions": "whoosh", "transition": "cut",
                    "spoken_line": "He launched across the sofa.",
                },
                {
                    "scene_id": "s3", "start_time": 8, "end_time": 12,
                    "visual_description": "Cat confused", "character_reference": "Miso",
                    "camera_movement": "zoom_out", "action": "looks at paw",
                    "lighting": "warm", "environment": "room",
                    "image_prompt": "confused tabby cat looking at paw", "video_prompt": "zoom out",
                    "audio_instructions": "chime", "transition": "cut",
                    "spoken_line": "Nothing was under his paw.",
                },
            ],
            "voiceover": "Miso spotted something weird. He launched across the sofa. Nothing was under his paw.",
            "caption": "Every cat ever",
            "hashtags": ["#cat", "#fyp"],
            "ai_disclosure_required": True,
        }
        mock_triklz = Triklz27Client(
            api_key="test-key",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    json={"choices": [{"message": {"content": json.dumps(mock_json)}}]},
                )
            ),
        )
        router = ModelRouter(budget, [mock_triklz], [], [])
        editorial = EditorialEngine(router)
        script = await editorial.generate_script("animals", "Miso", "tabby cat", "laser dot")
        assert len(script.scenes) == 3
        assert script.ai_disclosure_required is True
    finally:
        await pool.close()