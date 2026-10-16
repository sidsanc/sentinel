"""INVARIANT: the alert is persisted before the model is called.

Why it matters: a model call is the least reliable step in the pipeline. If a provider
outage meant incoming alerts were silently dropped, the system would lose incidents
exactly when things are worst. The alert must survive a total failure of everything
downstream of it.

To verify this test really tests something, move the INSERT_ALERT call in api.py to
*after* the complete() call and watch it fail. (Recorded in BUILD_LOG.md.)
"""

import uuid

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient

from sentinel.api import app
from sentinel.errors import RetriableError


@pytest.fixture
def failing_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(
        prompt: str,
        *,
        run_id: str,
        system: str | None = None,
        prompt_version: str = "unversioned",
    ) -> None:
        raise RetriableError("provider is down")

    monkeypatch.setattr("sentinel.api.complete", _boom)


async def test_alert_persisted_even_when_model_call_fails(
    pool: asyncpg.Pool, failing_llm: None
) -> None:
    run_id = uuid.uuid4()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        response = await client.post(
            "/alerts",
            json={
                "run_id": str(run_id),
                "source": "prometheus",
                "service": "checkout",
                "severity": "critical",
                "summary": "p99 latency above 2s for 5 minutes",
            },
        )

    # The caller is told to retry...
    assert response.status_code == 503
    assert response.headers.get("Retry-After") == "5"

    # ...but the alert is already durably stored.
    async with pool.acquire() as conn:
        stored = await conn.fetchrow("select run_id, service from alerts where run_id = $1", run_id)
    assert stored is not None, "alert was lost when the model call failed"
    assert stored["service"] == "checkout"
