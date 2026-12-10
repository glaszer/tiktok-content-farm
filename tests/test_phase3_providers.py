import base64
from decimal import Decimal
import os

import httpx
import pytest

from backend.config import AppSettings
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from providers.base import ImageGenerationRequest, TTSRequest, TextGenerationRequest
from providers.image.cloudflare_ai import CloudflareWorkersAIProvider
from providers.router import ModelRouter
from providers.triklz27.client import Triklz27Client
from providers.tts.kokoro_client import KokoroTTSProvider


@pytest.fixture
async def db_pool():
    dsn = os.getenv("DATABASE_URL", "postgresql://spud:spud_local_pass@localhost:5432/tiktok_farm")
    pool = await create_db_pool(dsn)
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE TABLE budget_transactions, task_events, task_runs RESTART IDENTITY CASCADE")
    try:
        yield pool
    finally:
        await pool.close()


async def test_router_fallback_from_triklz_to_cloudflare(db_pool):
    budget = BudgetController(db_pool, AppSettings(allow_paid_requests=False))

    failing_triklz = Triklz27Client(
        api_key="test-key",
        transport=httpx.MockTransport(lambda req: httpx.Response(502, text="bad gateway")),
    )
    cf_fallback = CloudflareWorkersAIProvider(
        account_id="acc123",
        api_token="tok123",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"success": True, "result": {"response": "Fallback OK"}})
        ),
    )

    router = ModelRouter(budget, [failing_triklz, cf_fallback], [], [])
    resp = await router.run_text(TextGenerationRequest(prompt="ping"), scope="animals")

    assert resp.provider == "cloudflare_workers_ai"
    assert resp.text == "Fallback OK"


async def test_cloudflare_image_and_kokoro_tts_mocks(db_pool):
    budget = BudgetController(db_pool, AppSettings(allow_paid_requests=False))
    fake_png = b"\x89PNG\r\n\x1a\nfake"
    fake_wav = b"RIFF0000WAVEfmt "

    cf_image = CloudflareWorkersAIProvider(
        account_id="acc123",
        api_token="tok123",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={"success": True, "result": {"image": base64.b64encode(fake_png).decode("ascii")}},
            )
        ),
    )
    kokoro = KokoroTTSProvider(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=fake_wav))
    )

    router = ModelRouter(budget, [], [cf_image], [kokoro])

    img_resp = await router.run_image(
        ImageGenerationRequest(prompt="fluffy cat in neon alley", reference_images=[fake_png]),
        scope="animals",
    )
    tts_resp = await router.run_tts(TTSRequest(text="Look at this cat."), scope="animals")

    assert img_resp.image_bytes == fake_png
    assert img_resp.cost_usd == Decimal("0.0000")
    assert tts_resp.audio_bytes == fake_wav
    assert tts_resp.cost_usd == Decimal("0.0000")