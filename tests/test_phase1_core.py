from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from uuid import uuid4

import pytest

from backend.config import AppSettings
from backend.database.pool import create_db_pool
from backend.services.budget import (
    BudgetController,
    BudgetExceededError,
    PaidRequestsDisabledError,
)
from backend.services.tasks import TaskManager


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


async def test_budget_blocks_paid_when_disabled(db_pool):
    settings = AppSettings(allow_paid_requests=False, monthly_budget_usd=Decimal("10.00"))
    budget = BudgetController(db_pool, settings)

    with pytest.raises(PaidRequestsDisabledError):
        await budget.reserve("girls", Decimal("0.50"))


async def test_budget_reserve_commit_and_exhaustion(db_pool):
    settings = AppSettings(
        allow_paid_requests=True,
        monthly_budget_usd=Decimal("5.00"),
        daily_budget_usd=Decimal("3.00"),
        girls_budget_usd=Decimal("2.50"),
    )
    budget = BudgetController(db_pool, settings)

    res_id = await budget.reserve("girls", Decimal("2.00"))
    await budget.commit(res_id, Decimal("1.20"))
    await budget.commit(res_id, Decimal("1.20"))

    async with db_pool.acquire() as conn:
        total = await budget.get_total_utilization(conn)
        assert total == Decimal("1.2000")

    with pytest.raises(BudgetExceededError):
        await budget.reserve("girls", Decimal("1.50"))


async def test_task_idempotency_and_lease_recovery(db_pool):
    tm = TaskManager(db_pool)
    idem_key = f"render-{uuid4()}"

    first_id, created_1 = await tm.enqueue("video_render", idem_key, {"scene": 1})
    second_id, created_2 = await tm.enqueue("video_render", idem_key, {"scene": 1})

    assert created_1 is True
    assert created_2 is False
    assert first_id == second_id

    leased = await tm.lease_next("worker-1", lease_seconds=30)
    assert leased is not None
    assert leased.id == first_id
    assert leased.retry_count == 0

    async with db_pool.acquire() as conn:
        await conn.execute(
            "UPDATE task_runs SET lease_expires_at = $2 WHERE id = $1",
            first_id,
            datetime.now(timezone.utc) - timedelta(seconds=5),
        )

    recovered = await tm.lease_next("worker-2", lease_seconds=30)
    assert recovered is not None
    assert recovered.id == first_id
    assert recovered.retry_count == 1

    await tm.mark_succeeded(first_id, {"asset_key": "renders/test.mp4"})


async def test_task_retry_and_dead_letter(db_pool):
    tm = TaskManager(db_pool)
    task_id, _ = await tm.enqueue("ai_gen", f"gen-{uuid4()}", {}, max_retries=1)

    await tm.lease_next("worker-1")
    status_1 = await tm.mark_failed(task_id, "upstream 502", base_backoff_seconds=0)
    assert status_1 == "queued"

    await tm.lease_next("worker-1")
    status_2 = await tm.mark_failed(task_id, "upstream 502 again", base_backoff_seconds=0)
    assert status_2 == "failed"