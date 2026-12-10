from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4
import asyncpg

from backend.config import AppSettings

BudgetScope = Literal["global", "girls", "animals"]

_ADVISORY_LOCK_KEY = 904271001


class BudgetError(Exception):
    """Base error for budget guardrails."""


class PaidRequestsDisabledError(BudgetError):
    """Raised when ALLOW_PAID_REQUESTS is false and cost > 0."""


class BudgetExceededError(BudgetError):
    """Raised when reservation exceeds daily, monthly, or niche limit."""


@dataclass(frozen=True)
class BudgetSnapshot:
    scope: BudgetScope
    committed_usd: Decimal
    active_reserved_usd: Decimal
    total_utilized_usd: Decimal


class BudgetController:
    def __init__(self, pool: asyncpg.Pool, settings: AppSettings) -> None:
        self._pool = pool
        self._settings = settings

    def _limit_for_scope(self, scope: BudgetScope) -> Decimal:
        if scope == "girls":
            return self._settings.girls_budget_usd
        if scope == "animals":
            return self._settings.animals_budget_usd
        return self._settings.monthly_budget_usd

    async def get_usage(
        self,
        conn: asyncpg.Connection,
        scope: BudgetScope,
        window_sql: str = "date_trunc('month', now())",
    ) -> BudgetSnapshot:
        row = await conn.fetchrow(
            f"""
            SELECT
                COALESCE(SUM(CASE WHEN tx_type = 'commit' THEN amount_usd ELSE 0 END), 0) AS committed,
                COALESCE(SUM(CASE WHEN tx_type = 'reserve' THEN amount_usd
                                  WHEN tx_type = 'release' THEN -amount_usd
                                  ELSE 0 END), 0) AS reserved
            FROM budget_transactions
            WHERE scope = $1 AND created_at >= {window_sql}
            """,
            scope,
        )
        committed = Decimal(row["committed"])
        reserved = max(Decimal("0.0000"), Decimal(row["reserved"]))
        return BudgetSnapshot(
            scope=scope,
            committed_usd=committed,
            active_reserved_usd=reserved,
            total_utilized_usd=committed + reserved,
        )

    async def get_total_utilization(
        self,
        conn: asyncpg.Connection,
        window_sql: str = "date_trunc('month', now())",
    ) -> Decimal:
        row = await conn.fetchrow(
            f"""
            SELECT
                COALESCE(SUM(CASE WHEN tx_type = 'commit' THEN amount_usd ELSE 0 END), 0) AS committed,
                COALESCE(SUM(CASE WHEN tx_type = 'reserve' THEN amount_usd
                                  WHEN tx_type = 'release' THEN -amount_usd
                                  ELSE 0 END), 0) AS reserved
            FROM budget_transactions
            WHERE created_at >= {window_sql}
            """
        )
        return Decimal(row["committed"]) + max(Decimal("0.0000"), Decimal(row["reserved"]))

    async def reserve(
        self,
        scope: BudgetScope,
        estimated_cost_usd: Decimal,
        task_id: UUID | None = None,
        reservation_id: UUID | None = None,
    ) -> UUID:
        if estimated_cost_usd < Decimal("0"):
            raise BudgetError("Estimated cost cannot be negative.")

        if estimated_cost_usd > Decimal("0") and not self._settings.allow_paid_requests:
            raise PaidRequestsDisabledError(
                "Paid requests are disabled (ALLOW_PAID_REQUESTS=false)."
            )

        res_id = reservation_id or uuid4()

        async with self._pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock($1)", _ADVISORY_LOCK_KEY)

                existing = await conn.fetchval(
                    "SELECT reservation_id FROM budget_transactions WHERE reservation_id = $1 AND tx_type = 'reserve'",
                    res_id,
                )
                if existing is not None:
                    return res_id

                if scope != "global":
                    niche_snap = await self.get_usage(conn, scope)
                    niche_limit = self._limit_for_scope(scope)
                    if niche_snap.total_utilized_usd + estimated_cost_usd > niche_limit:
                        raise BudgetExceededError(
                            f"Niche '{scope}' limit exceeded: {niche_snap.total_utilized_usd} + {estimated_cost_usd} > {niche_limit}"
                        )

                global_monthly = await self.get_total_utilization(conn, "date_trunc('month', now())")
                if global_monthly + estimated_cost_usd > self._settings.monthly_budget_usd:
                    raise BudgetExceededError(
                        f"Monthly global limit exceeded: {global_monthly} + {estimated_cost_usd} > {self._settings.monthly_budget_usd}"
                    )

                global_daily = await self.get_total_utilization(conn, "date_trunc('day', now())")
                if global_daily + estimated_cost_usd > self._settings.daily_budget_usd:
                    raise BudgetExceededError(
                        f"Daily global limit exceeded: {global_daily} + {estimated_cost_usd} > {self._settings.daily_budget_usd}"
                    )

                await conn.execute(
                    """
                    INSERT INTO budget_transactions (reservation_id, scope, task_id, tx_type, amount_usd)
                    VALUES ($1, $2, $3, 'reserve', $4)
                    """,
                    res_id,
                    scope,
                    task_id,
                    estimated_cost_usd,
                )

        return res_id

    async def commit(self, reservation_id: UUID, actual_cost_usd: Decimal) -> None:
        if actual_cost_usd < Decimal("0"):
            raise BudgetError("Actual cost cannot be negative.")

        async with self._pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock($1)", _ADVISORY_LOCK_KEY)

                reserve_row = await conn.fetchrow(
                    """
                    SELECT scope, task_id, amount_usd
                    FROM budget_transactions
                    WHERE reservation_id = $1 AND tx_type = 'reserve'
                    """,
                    reservation_id,
                )
                if reserve_row is None:
                    raise BudgetError(f"Reservation {reservation_id} not found.")

                already_committed = await conn.fetchval(
                    "SELECT 1 FROM budget_transactions WHERE reservation_id = $1 AND tx_type = 'commit'",
                    reservation_id,
                )
                if already_committed:
                    return

                await conn.execute(
                    """
                    INSERT INTO budget_transactions (reservation_id, scope, task_id, tx_type, amount_usd)
                    VALUES ($1, $2, $3, 'commit', $4)
                    ON CONFLICT (reservation_id, tx_type) DO NOTHING
                    """,
                    reservation_id,
                    reserve_row["scope"],
                    reserve_row["task_id"],
                    actual_cost_usd,
                )
                await conn.execute(
                    """
                    INSERT INTO budget_transactions (reservation_id, scope, task_id, tx_type, amount_usd)
                    VALUES ($1, $2, $3, 'release', $4)
                    ON CONFLICT (reservation_id, tx_type) DO NOTHING
                    """,
                    reservation_id,
                    reserve_row["scope"],
                    reserve_row["task_id"],
                    reserve_row["amount_usd"],
                )

    async def release(self, reservation_id: UUID) -> None:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock($1)", _ADVISORY_LOCK_KEY)

                reserve_row = await conn.fetchrow(
                    """
                    SELECT scope, task_id, amount_usd
                    FROM budget_transactions
                    WHERE reservation_id = $1 AND tx_type = 'reserve'
                    """,
                    reservation_id,
                )
                if reserve_row is None:
                    raise BudgetError(f"Reservation {reservation_id} not found.")

                await conn.execute(
                    """
                    INSERT INTO budget_transactions (reservation_id, scope, task_id, tx_type, amount_usd)
                    VALUES ($1, $2, $3, 'release', $4)
                    ON CONFLICT (reservation_id, tx_type) DO NOTHING
                    """,
                    reservation_id,
                    reserve_row["scope"],
                    reserve_row["task_id"],
                    reserve_row["amount_usd"],
                )