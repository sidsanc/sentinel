"""INVARIANT: migrations apply cleanly, reverse exactly, and the runner never mistakes a
reversal for a migration.

Why it matters, three separate ways:

  * The runner globs `*.sql`. `001_init.down.sql` matches, and without a filter it would be
    applied as a migration named `001_init.down` -- dropping every table on the next
    `make up`. That bug was found and fixed (d7f9e89) with no test, so nothing stops it
    coming back.
  * CONSTRAINTS #10: every schema change ships its reversal. That was a rule a reviewer had to
    remember. Now a migration without a `.down.sql` fails the build.
  * A reversal nobody has ever run is a guess. ROLLBACK.md tells a person to apply these by
    hand, under pressure, which is the worst moment to learn one is wrong. So each is run, in
    reverse order, and must put the schema back exactly as it was before that migration.

The round trip runs on a scratch database, never the test one the other tests share.

To verify these tests really test something: remove the `.down.sql` filter in
`migrate._migration_files`, delete a down-migration, or damage one (e.g. drop a column it
should keep) and watch the matching test fail.
"""

import shutil
from pathlib import Path
from urllib.parse import urlparse

import asyncpg
import pytest

from sentinel import migrate
from tests.safety import database_name, require_test_database

REAL_MIGRATIONS = Path(migrate.MIGRATIONS_DIR)
SCRATCH = "sentinel_migration_test"


def _up_files() -> list[Path]:
    return sorted(p for p in REAL_MIGRATIONS.glob("*.sql") if not p.name.endswith(".down.sql"))


# -- the runner ---------------------------------------------------------------------------


def test_the_runner_never_selects_a_down_migration() -> None:
    selected = migrate._migration_files()
    assert selected, "the runner found no migrations at all"
    assert not [p.name for p in selected if p.name.endswith(".down.sql")], (
        "the runner would apply a reversal as if it were a migration, dropping tables on "
        "the next `make up`"
    )
    assert [p.name for p in selected] == [p.name for p in _up_files()]


def test_every_migration_ships_its_reversal() -> None:
    """CONSTRAINTS #10, as a failing build instead of a thing to remember."""
    missing = [
        p.name
        for p in _up_files()
        if not (p.with_suffix("").with_name(p.stem + ".down.sql")).exists()
    ]
    assert not missing, f"migrations without a .down.sql: {missing}"


def test_migrations_are_numbered_without_gaps_or_duplicates() -> None:
    numbers = [int(p.name.split("_", 1)[0]) for p in _up_files()]
    assert numbers == list(range(1, len(numbers) + 1)), f"migration numbers are {numbers}"


# -- the round trip -----------------------------------------------------------------------


async def _snapshot(conn: asyncpg.Connection) -> dict[str, list[tuple[object, ...]]]:
    """Everything about the schema that a reversal is supposed to restore.

    `schema_migrations` is excluded: 001's reversal deliberately leaves the ledger of what has
    been applied, and the test removes the single row by hand, as ROLLBACK.md instructs.
    """
    return {
        "columns": [
            tuple(r)
            for r in await conn.fetch(
                "select table_name, column_name, data_type, is_nullable, column_default "
                "from information_schema.columns where table_schema = 'public' "
                "and table_name <> 'schema_migrations' order by 1, 2"
            )
        ],
        "constraints": [
            tuple(r)
            for r in await conn.fetch(
                "select conrelid::regclass::text, conname, pg_get_constraintdef(oid) "
                "from pg_constraint where connamespace = 'public'::regnamespace "
                "and conrelid::regclass::text <> 'schema_migrations' order by 1, 2"
            )
        ],
        "indexes": [
            tuple(r)
            for r in await conn.fetch(
                "select tablename, indexname, indexdef from pg_indexes "
                "where schemaname = 'public' and tablename <> 'schema_migrations' order by 1, 2"
            )
        ],
        "triggers": [
            tuple(r)
            for r in await conn.fetch(
                "select event_object_table, trigger_name from information_schema.triggers "
                "where trigger_schema = 'public' order by 1, 2"
            )
        ],
        "functions": [
            tuple(r)
            for r in await conn.fetch(
                "select routine_name from information_schema.routines "
                "where routine_schema = 'public' order by 1"
            )
        ],
    }


@pytest.fixture
async def scratch_url(postgres_url: str) -> str:
    """A fresh, empty database for the round trip, dropped and recreated each run."""
    parsed = urlparse(postgres_url)
    url = parsed._replace(path=f"/{SCRATCH}").geturl()
    require_test_database(url)
    admin = await asyncpg.connect(parsed._replace(path="/postgres").geturl())
    try:
        await admin.execute(f'drop database if exists "{SCRATCH}" with (force)')
        await admin.execute(f'create database "{SCRATCH}"')
    finally:
        await admin.close()
    assert database_name(url) == SCRATCH
    return url


async def test_each_migration_applies_and_its_reversal_restores_the_schema_exactly(
    scratch_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ups = _up_files()
    conn = await asyncpg.connect(scratch_url)
    try:
        # -- up, one migration at a time, through the real runner -----------------------
        # Down files are copied alongside so the runner's filter is exercised too.
        snapshots: list[dict[str, list[tuple[object, ...]]]] = []
        for n, up in enumerate(ups, start=1):
            shutil.copy(up, tmp_path / up.name)
            shutil.copy(REAL_MIGRATIONS / f"{up.stem}.down.sql", tmp_path / f"{up.stem}.down.sql")
            monkeypatch.setattr(migrate, "MIGRATIONS_DIR", tmp_path)
            applied = await migrate.apply_migrations(conn)
            assert applied == [up.stem], f"step {n} applied {applied}, expected only {up.stem}"
            snapshots.append(await _snapshot(conn))

        assert await migrate.apply_migrations(conn) == [], "the runner is not idempotent"

        # -- down, newest first, each by hand exactly as ROLLBACK.md says ----------------
        empty = {key: [] for key in snapshots[0]}
        for n in range(len(ups), 0, -1):
            up = ups[n - 1]
            await conn.execute((REAL_MIGRATIONS / f"{up.stem}.down.sql").read_text("utf-8"))
            await conn.execute("delete from schema_migrations where version = $1", up.stem)
            expected = snapshots[n - 2] if n > 1 else empty
            after = await _snapshot(conn)
            for key in expected:
                assert after[key] == expected[key], (
                    f"reversing {up.stem} left the schema different from before it, in {key!r}:\n"
                    f"  expected {expected[key]}\n  got      {after[key]}"
                )

        # -- and the whole stack applies again after being torn down ---------------------
        again = await migrate.apply_migrations(conn)
        assert again == [p.stem for p in ups]
        assert await _snapshot(conn) == snapshots[-1]
    finally:
        await conn.close()
