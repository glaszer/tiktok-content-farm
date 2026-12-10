from pathlib import Path
import asyncpg


async def apply_migrations(pool: asyncpg.Pool, migrations_dir: Path = Path("migrations")) -> list[str]:
    applied_now: list[str] = []
    sql_files = sorted(migrations_dir.glob("*.sql"))

    async with pool.acquire() as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )

        rows = await conn.fetch("SELECT filename FROM schema_migrations")
        already_applied = {row["filename"] for row in rows}

        for sql_file in sql_files:
            if sql_file.name in already_applied:
                continue
            sql_text = sql_file.read_text(encoding="utf-8")
            async with conn.transaction():
                await conn.execute(sql_text)
                await conn.execute(
                    "INSERT INTO schema_migrations (filename) VALUES ($1)",
                    sql_file.name,
                )
            applied_now.append(sql_file.name)

    return applied_now