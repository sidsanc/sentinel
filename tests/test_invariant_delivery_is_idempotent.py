"""INVARIANT: delivering the same alert twice produces one incident and one model call.

Why it matters: alert sources retry. Prometheus Alertmanager will re-deliver a firing
alert on its repeat interval, and webhooks are famously at-least-once. Without this,
a flapping alert would open duplicate incidents and pay for duplicate model calls --
the exact failure the idempotency ledger in M6 generalises.

To verify this test really tests something, drop the `on conflict (run_id) do nothing`
clause from INSERT_ALERT in queries.py and watch it fail.
"""

import uuid

import asyncpg
from httpx import ASGITransport, AsyncClient

from sentinel.api import app


async def test_duplicate_delivery_creates_one_alert_and_one_model_call(
    pool: asyncpg.Pool, fake_llm: list[dict[str, str]]
) -> None:
    run_id = uuid.uuid4()
    body = {
        "run_id": str(run_id),
        "source": "alertmanager",
        "service": "cart",
        "severity": "warning",
        "summary": "error rate 4% over 10m",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post("/alerts", json=body)
        second = await client.post("/alerts", json=body)

    assert first.status_code == 200
    assert second.status_code == 200

    assert first.json()["deduplicated"] is False
    assert second.json()["deduplicated"] is True

    # The model was consulted exactly once, not twice.
    assert len(fake_llm) == 1, f"model called {len(fake_llm)} times for one incident"

    async with pool.acquire() as conn:
        alerts = await conn.fetchval("select count(*) from alerts where run_id = $1", run_id)
        investigations = await conn.fetchval(
            "select count(*) from investigations where run_id = $1", run_id
        )

    assert alerts == 1
    assert investigations == 1

    # And the reported cost did not double.
    assert second.json()["total_cost_microdollars"] == 1234
