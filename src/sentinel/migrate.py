"""Migration runner. Plain numbered .sql files, applied in order, exactly once.

No Alembic. The whole mechanism is: list the files, ask the database which versions it
has already seen, run the rest inside a transaction. You can read it in one sitting,
which matters more than features you will not use.
"""

import asyncio
import sys
from pathlib import Path

import asyncpg

from sentinel.config import get_settings
from sentinel.queries import RECORD_MIGRATION, SELECT_APPLIED_MIGRATIONS

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def _migration_files() -> list[Path]:
    """Up-migrations only, in filename order.

    `*.down.sql` files are reversals (see ROLLBACK.md) and must never be applied
    automatically — they drop tables. Without this filter the runner would treat
    `001_init.down.sql` as migration `001_init.down` and cheerfully destroy the schema
    on the next `make up`.
    """
    return sorted(p for p in MIGRATIONS_DIR.glob("*.sql") if not p.name.endswith(".down.sql"))


async def apply_migrations(conn: asyncpg.Connection) -> list[str]:
    """Apply every migration the database has not seen. Returns those applied now."""
    # Bootstrap: the table that tracks migrations is itself created by 001, so on a
    # fresh database this query fails. That is expected.
    try:
        rows = await conn.fetch(SELECT_APPLIED_MIGRATIONS)
        applied = {r["version"] for r in rows}
    except asyncpg.UndefinedTableError:
        applied = set()

    newly_applied: list[str] = []
    for path in _migration_files():
        version = path.stem
        if version in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        # One transaction per migration: either the whole file lands or none of it does.
        async with conn.transaction():
            await conn.execute(sql)
            await conn.execute(RECORD_MIGRATION, version)
        newly_applied.append(version)

    return newly_applied


async def _main() -> None:
    settings = get_settings()
    conn = await asyncpg.connect(settings.database_url)
    try:
        applied = await apply_migrations(conn)
    finally:
        await conn.close()

    if applied:
        print(f"applied: {', '.join(applied)}")
    else:
        print("up to date")


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except Exception as exc:  # noqa: BLE001 - top-level boundary: report and exit non-zero
        print(f"migration failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
