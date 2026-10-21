"""Refuse to run the suite against a database that is not a test database.

The `pool` fixture empties the alerts table before every test. Pointed at the database the
running app uses, that silently destroys development data. This module is the guard, and the
reason it is a refusal rather than a naming convention is that a convention is exactly what
`make test-docker` quietly violated.
"""

import re
from urllib.parse import urlparse

import asyncpg

# `test`, or anything ending in `_test`. "latest" and "sentinel_test_backup" do not match:
# the guard is about the name *being* a test database, not merely containing the word.
_TEST_NAME = re.compile(r"^(?:[a-z0-9_]*_)?test$")


def database_name(url: str) -> str:
    return urlparse(url).path.lstrip("/")


def require_test_database_name(name: str) -> None:
    if not _TEST_NAME.match(name):
        raise RuntimeError(
            f"refusing to run the test suite against database {name!r}: the fixtures truncate "
            "tables, and only a database named `test` or ending `_test` may be used. "
            "Point SENTINEL_TEST_DATABASE_URL at e.g. .../sentinel_test."
        )


def require_test_database(url: str) -> None:
    require_test_database_name(database_name(url))


async def ensure_database(url: str) -> None:
    """Create the test database if it does not exist yet. Only ever called after the guard."""
    require_test_database(url)
    name = database_name(url)
    admin_url = urlparse(url)._replace(path="/postgres").geturl()
    conn = await asyncpg.connect(admin_url)
    try:
        if not await conn.fetchval("select 1 from pg_database where datname = $1", name):
            # The name was validated against a strict pattern above, so quoting it is safe.
            await conn.execute(f'create database "{name}"')
    finally:
        await conn.close()
