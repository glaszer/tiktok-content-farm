import json
import os
import httpx
import pytest

from backend.config import AppSettings
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from backend.services.director import DirectorEngine
from providers.router import ModelRouter
from providers.triklz27.client import Triklz27Client


@pytest.mark.asyncio
async def test_director_picks_highest_non_duplicate_and_applies_brand():
    dsn = os.getenv("DATABASE_URL", "postgresql://spud:spud_local_pass@localhost:5432/tiktok_farm")
    pool = await create_db_pool(dsn)
    try:
        budget = BudgetController(pool, AppSettings(allow_paid_requests=False))
        mock_candidates = {
            "candidates": [
                {
                    "title": "Old Repeated Story",
                    "category": "comedy",
                    "concept": "Old Repeated Story",
                    "mood": "chaotic_comedy",
                    "scores": {
                        "hook_potential": 19, "emotional_appeal": 14, "originality": 14,
                        "watch_potential": 14, "replay_potential": 9, "share_potential": 9,
                        "story_clarity": 9, "production_cost": 4,
                    },
                },
                {
                    "title": "Miso Discovers Rain On Window",
                    "category": "cozy",
                    "concept": "Cat tries to catch raindrops from inside a warm lamp-lit window",
                    "mood": "late_night_mystery",
                    "scores": {
                        "hook_potential": 17, "emotional_appeal": 13, "originality": 13,
                        "watch_potential": 13, "replay_potential": 8, "share_potential": 8,
                        "story_clarity": 9, "production_cost": 4,
                    },
                },
            ]
        }
        mock_triklz = Triklz27Client(
            api_key="test-key",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(mock_candidates)}}]})
            ),
        )
        router = ModelRouter(budget, [mock_triklz], [], [])
        director = DirectorEngine(router)

        brand = {
            "display_name": "Miso After Dark",
            "channel_handle": "@miso.afterdark",
            "palette": {"bg_hex": "#0B1020", "primary_hex": "#FDE047", "secondary_hex": "#38BDF8"},
            "signature_style": "Nocturnal cozy low-poly",
            "allowed_skills": ["low-poly", "kurzgesagt"],
        }
        plan = await director.brainstorm_and_select(
            niche="animals",
            brand_profile=brand,
            character_name="Miso",
            character_prompt="British Shorthair cat",
            recent_titles=["Old Repeated Story"],
            forced_topic="auto",
        )
        assert plan.idea_title == "Miso Discovers Rain On Window"
        assert plan.channel_handle == "@miso.afterdark"
        assert plan.palette["primary_hex"] == "#FDE047"
        assert plan.mood == "late_night_mystery"
        assert plan.skill_name == "low-poly"
    finally:
        await pool.close()