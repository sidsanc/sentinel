"""Test fixtures.

The datastore is never mocked. A real Postgres starts in a container, migrations run
against it, and the tests talk to it. Mocking the store would hide exactly the class of
bug this project exists to catch -- and by M6 those bugs are the whole point.

The *model* is faked, because it must be: tests have to be deterministic and free.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator

import asyncpg
import pytest
from testcontainers.postgres import PostgresContainer

from sentinel import db
from sentinel.config import get_settings
from sentinel.migrate import apply_migrations
from sentinel.models import LlmResult
from tests.safety import ensure_database, require_test_database, require_test_database_name


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """A real Postgres for the whole session.

    Two ways to get one, in priority order:

    1. SENTINEL_TEST_DATABASE_URL is set -- use that server. This is how the tests run
       inside the app container (`make test-docker`), pointed at the compose Postgres.
       Running testcontainers from inside a container would need docker-in-docker.
    2. Otherwise start a throwaway container via testcontainers. This is the default
       when running on the host.

    Either way it is a real Postgres. The datastore is never mocked.
    """
    import os

    existing = os.environ.get("SENTINEL_TEST_DATABASE_URL")
    if existing:
        # The fixtures truncate tables. Never against a database that is not clearly a test
        # one -- make test-docker once pointed this at the database the app uses.
        require_test_database(existing)
        asyncio.run(ensure_database(existing))
        yield existing
        return

    with PostgresContainer("postgres:16-alpine") as pg:
        # testcontainers hands back a SQLAlchemy-style URL; asyncpg wants a plain one.
        url = pg.get_connection_url().replace("postgresql+psycopg2://", "postgresql://")
        yield url


@pytest.fixture(scope="session", autouse=True)
def _configure(postgres_url: str) -> Iterator[None]:
    import os

    os.environ["SENTINEL_DATABASE_URL"] = postgres_url
    os.environ["SENTINEL_TRACES_ENABLED"] = "false"
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(scope="session")
async def _migrated(postgres_url: str, _configure: None) -> None:
    conn = await asyncpg.connect(postgres_url)
    try:
        await apply_migrations(conn)
    finally:
        await conn.close()


@pytest.fixture
async def pool(_migrated: None) -> AsyncIterator[asyncpg.Pool]:
    p = await db.connect()
    # Each test starts from an empty table set. Cascade cleans investigations too.
    async with p.acquire() as conn:
        # Second line of defence, checked against the server rather than the URL we were
        # handed: whatever got us here, we are about to truncate THIS database.
        require_test_database_name(await conn.fetchval("select current_database()"))
        await conn.execute("truncate alerts cascade")
    yield p
    await db.disconnect()


@pytest.fixture
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    """Replace the model call with a deterministic stub.

    Returns a list that records each call, so a test can assert the model was *not*
    called -- which is how the deduplication invariant is proved.
    """
    calls: list[dict[str, str]] = []

    # Signature mirrors llm.complete exactly, deliberately. If the real signature
    # changes, these tests break loudly rather than silently drifting out of date.
    async def _fake(
        prompt: str,
        *,
        run_id: str,
        system: str | None = None,
        prompt_version: str = "unversioned",
    ) -> LlmResult:
        calls.append({"prompt": prompt, "run_id": run_id})
        return LlmResult(
            model="fake/test-model",
            text="Most likely a downstream dependency timeout.",
            prompt_tokens=42,
            completion_tokens=11,
            cost_microdollars=1234,
            latency_ms=7,
        )

    monkeypatch.setattr("sentinel.api.complete", _fake)
    return calls
