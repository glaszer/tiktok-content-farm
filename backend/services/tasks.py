from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID
import asyncpg


@dataclass(frozen=True)
class TaskRecord:
    id: UUID
    task_type: str
    idempotency_key: str
    status: str
    priority: int
    input_payload: dict[str, Any]
    retry_count: int
    max_retries: int
    cost_estimate_usd: Decimal


class TaskManager:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def enqueue(
        self,
        task_type: str,
        idempotency_key: str,
        input_payload: dict[str, Any],
        priority: int = 100,
        max_retries: int = 3,
        cost_estimate_usd: Decimal = Decimal("0.0000"),
        parent_task_id: UUID | None = None,
    ) -> tuple[UUID, bool]:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    """
                    INSERT INTO task_runs (
                        task_type, parent_task_id, idempotency_key, status,
                        priority, input_payload, max_retries, cost_estimate_usd
                    )
                    VALUES ($1, $2, $3, 'queued', $4, $5, $6, $7)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING id
                    """,
                    task_type,
                    parent_task_id,
                    idempotency_key,
                    priority,
                    input_payload,
                    max_retries,
                    cost_estimate_usd,
                )
                if row is not None:
                    task_id: UUID = row["id"]
                    await conn.execute(
                        "INSERT INTO task_events (task_id, event_type, details) VALUES ($1, 'enqueued', $2)",
                        task_id,
                        {"priority": priority},
                    )
                    return task_id, True

                existing_id: UUID = await conn.fetchval(
                    "SELECT id FROM task_runs WHERE idempotency_key = $1",
                    idempotency_key,
                )
                return existing_id, False

    async def lease_next(
        self,
        worker_id: str,
        task_types: list[str] | None = None,
        lease_seconds: int = 60,
    ) -> TaskRecord | None:
        lease_until = datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)

        async with self._pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    """
                    UPDATE task_runs
                    SET status = 'failed',
                        completed_at = now(),
                        error_details = COALESCE(error_details, '') || ' [Lease expired, retries exhausted]'
                    WHERE status IN ('leased', 'running')
                      AND lease_expires_at < now()
                      AND retry_count >= max_retries
                    """
                )

                type_filter = "AND task_type = ANY($3::text[])" if task_types else ""
                params: list[Any] = [worker_id, lease_until]
                if task_types:
                    params.append(task_types)

                row = await conn.fetchrow(
                    f"""
                    WITH candidate AS (
                        SELECT id, status AS previous_status
                        FROM task_runs
                        WHERE (
                            (status = 'queued' AND next_run_at <= now())
                            OR
                            (status IN ('leased', 'running') AND lease_expires_at < now() AND retry_count < max_retries)
                        )
                        {type_filter}
                        ORDER BY priority ASC, created_at ASC
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE task_runs t
                    SET status = 'leased',
                        leased_by = $1,
                        lease_expires_at = $2,
                        started_at = COALESCE(t.started_at, now()),
                        retry_count = CASE
                            WHEN c.previous_status IN ('leased', 'running') THEN t.retry_count + 1
                            ELSE t.retry_count
                        END
                    FROM candidate c
                    WHERE t.id = c.id
                    RETURNING t.id, t.task_type, t.idempotency_key, t.status, t.priority,
                              t.input_payload, t.retry_count, t.max_retries, t.cost_estimate_usd
                    """,
                    *params,
                )
                if row is None:
                    return None

                await conn.execute(
                    "INSERT INTO task_events (task_id, event_type, details) VALUES ($1, 'leased', $2)",
                    row["id"],
                    {"worker_id": worker_id, "retry_count": row["retry_count"]},
                )
                return TaskRecord(
                    id=row["id"],
                    task_type=row["task_type"],
                    idempotency_key=row["idempotency_key"],
                    status=row["status"],
                    priority=row["priority"],
                    input_payload=row["input_payload"],
                    retry_count=row["retry_count"],
                    max_retries=row["max_retries"],
                    cost_estimate_usd=Decimal(row["cost_estimate_usd"]),
                )

    async def mark_succeeded(
        self,
        task_id: UUID,
        output_ref: dict[str, Any] | None = None,
        actual_cost_usd: Decimal | None = None,
    ) -> None:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    """
                    UPDATE task_runs
                    SET status = 'succeeded',
                        output_ref = $2,
                        actual_cost_usd = $3,
                        lease_expires_at = NULL,
                        completed_at = now()
                    WHERE id = $1
                    """,
                    task_id,
                    output_ref,
                    actual_cost_usd,
                )
                await conn.execute(
                    "INSERT INTO task_events (task_id, event_type, details) VALUES ($1, 'succeeded', '{}'::jsonb)",
                    task_id,
                )

    async def mark_failed(
        self,
        task_id: UUID,
        error_details: str,
        base_backoff_seconds: int = 10,
    ) -> str:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT retry_count, max_retries FROM task_runs WHERE id = $1 FOR UPDATE",
                    task_id,
                )
                if row is None:
                    raise ValueError(f"Task {task_id} not found")

                next_retry = row["retry_count"] + 1
                if next_retry > row["max_retries"]:
                    await conn.execute(
                        """
                        UPDATE task_runs
                        SET status = 'failed',
                            error_details = $2,
                            lease_expires_at = NULL,
                            completed_at = now()
                        WHERE id = $1
                        """,
                        task_id,
                        error_details,
                    )
                    await conn.execute(
                        "INSERT INTO task_events (task_id, event_type, details) VALUES ($1, 'dead_lettered', $2)",
                        task_id,
                        {"error": error_details},
                    )
                    return "failed"

                delay_sec = base_backoff_seconds * (2 ** row["retry_count"])
                next_run = datetime.now(timezone.utc) + timedelta(seconds=delay_sec)
                await conn.execute(
                    """
                    UPDATE task_runs
                    SET status = 'queued',
                        retry_count = $2,
                        next_run_at = $3,
                        lease_expires_at = NULL,
                        leased_by = NULL,
                        error_details = $4
                    WHERE id = $1
                    """,
                    task_id,
                    next_retry,
                    next_run,
                    error_details,
                )
                await conn.execute(
                    "INSERT INTO task_events (task_id, event_type, details) VALUES ($1, 'retry_scheduled', $2)",
                    task_id,
                    {"retry_count": next_retry, "delay_seconds": delay_sec, "error": error_details},
                )
                return "queued"