"""Database connection pool.

A pool is a set of already-open connections that requests borrow and return. Opening a
Postgres connection takes milliseconds; doing that per request wastes most of your
latency budget on handshakes.

The pool is created once at application startup and closed at shutdown. Nothing else in
the codebase opens a connection.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

from sentinel.config import get_settings
from sentinel.errors import TerminalError

_pool: asyncpg.Pool | None = None


async def connect() -> asyncpg.Pool:
    """Open the pool. Called once, from the FastAPI lifespan."""
    global _pool
    if _pool is None:
        settings = get_settings()
        _pool = await asyncpg.create_pool(
            settings.database_url,
            min_size=2,
            max_size=10,
            command_timeout=30,
        )
    return _pool


async def disconnect() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise TerminalError(
            "Database pool is not open. connect() must run during application startup; "
            "in tests, use the `pool` fixture."
        )
    return _pool


@asynccontextmanager
async def acquire() -> AsyncIterator[asyncpg.Connection]:
    """Borrow a connection, and always give it back, including on error."""
    pool = get_pool()
    async with pool.acquire() as conn:
        yield conn
