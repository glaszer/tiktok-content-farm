from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any
from uuid import UUID

import asyncpg
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from backend.config import get_settings
from backend.database.migrate import apply_migrations
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from backend.services.tasks import TaskManager


class EnqueueTaskRequest(BaseModel):
    task_type: str = Field(min_length=2, max_length=64)
    idempotency_key: str = Field(min_length=4, max_length=128)
    input_payload: dict[str, Any] = Field(default_factory=dict)
    priority: int = Field(default=100, ge=1, le=1000)
    max_retries: int = Field(default=3, ge=0, le=10)
    cost_estimate_usd: Decimal = Field(default=Decimal("0.0000"), ge=0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    pool = await create_db_pool(settings.database_url)
    await apply_migrations(pool)
    app.state.settings = settings
    app.state.db_pool = pool
    app.state.task_manager = TaskManager(pool)
    app.state.budget = BudgetController(pool, settings)
    try:
        yield
    finally:
        await pool.close()


app = FastAPI(title="TikTok Content Farm Control Plane", version="0.1.0", lifespan=lifespan)


@app.get("/health")
async def health_check(request: Request) -> dict[str, Any]:
    pool: asyncpg.Pool = request.app.state.db_pool
    async with pool.acquire() as conn:
        db_ok = await conn.fetchval("SELECT 1")
    return {
        "status": "ok" if db_ok == 1 else "degraded",
        "postgres": "up",
        "allow_paid_requests": request.app.state.settings.allow_paid_requests,
    }


@app.post("/tasks", status_code=201)
async def enqueue_task(body: EnqueueTaskRequest, request: Request) -> dict[str, Any]:
    tm: TaskManager = request.app.state.task_manager
    task_id, created = await tm.enqueue(
        task_type=body.task_type,
        idempotency_key=body.idempotency_key,
        input_payload=body.input_payload,
        priority=body.priority,
        max_retries=body.max_retries,
        cost_estimate_usd=body.cost_estimate_usd,
    )
    return {"task_id": str(task_id), "created": created}


@app.get("/tasks/{task_id}")
async def get_task(task_id: UUID, request: Request) -> dict[str, Any]:
    pool: asyncpg.Pool = request.app.state.db_pool
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, task_type, status, retry_count, max_retries, error_details, created_at FROM task_runs WHERE id = $1",
            task_id,
        )
    if row is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return dict(row)


@app.get("/budget/summary")
async def budget_summary(request: Request) -> dict[str, Any]:
    pool: asyncpg.Pool = request.app.state.db_pool
    budget: BudgetController = request.app.state.budget
    settings = request.app.state.settings
    async with pool.acquire() as conn:
        monthly_total = await budget.get_total_utilization(conn, "date_trunc('month', now())")
        daily_total = await budget.get_total_utilization(conn, "date_trunc('day', now())")
    return {
        "allow_paid_requests": settings.allow_paid_requests,
        "monthly_limit_usd": str(settings.monthly_budget_usd),
        "monthly_utilized_usd": str(monthly_total),
        "daily_limit_usd": str(settings.daily_budget_usd),
        "daily_utilized_usd": str(daily_total),
    }