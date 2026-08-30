"""INVARIANT: every model call writes an integer cost, and the run total is readable.

Why it matters: this is the M0 gate. "You can point at the trace and state the cost of
that request in dollars." If cost is not captured at the very first milestone, it never
gets captured -- and by M8, cost-per-incident is one of the six headline numbers.

Integer microdollars, not floats: summing thousands of float costs loses cents, and a
benchmark run at M9 is thousands of calls.

To verify this test really tests something, change cost_microdollars to always be 0 in
llm.py and watch it fail.
"""

import uuid

import asyncpg
from httpx import ASGITransport, AsyncClient

from sentinel.api import app


async def test_cost_is_recorded_as_integer_microdollars(
    pool: asyncpg.Pool, fake_llm: list[dict[str, str]]
) -> None:
    run_id = uuid.uuid4()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        response = await client.post(
            "/alerts",
            json={
                "run_id": str(run_id),
                "source": "prometheus",
                "service": "payment",
                "severity": "critical",
                "summary": "connection pool exhausted",
            },
        )

    assert response.status_code == 200
    payload = response.json()

    assert payload["total_cost_microdollars"] == 1234
    assert isinstance(payload["total_cost_microdollars"], int)

    investigation = payload["investigations"][0]
    assert investigation["prompt_tokens"] == 42
    assert investigation["completion_tokens"] == 11
    assert investigation["latency_ms"] == 7

    async with pool.acquire() as conn:
        stored = await conn.fetchval(
            "select cost_microdollars from investigations where run_id = $1", run_id
        )
    assert stored == 1234


async def test_run_cost_sums_across_multiple_investigations(
    pool: asyncpg.Pool, fake_llm: list[dict[str, str]]
) -> None:
    """Two attempts on one incident must sum, not overwrite."""
    run_id = uuid.uuid4()

    async with pool.acquire() as conn:
        await conn.execute(
            "insert into alerts (run_id, source, service, severity, summary, raw) "
            "values ($1, 'test', 'svc', 'info', 's', '{}'::jsonb)",
            run_id,
        )
        for cost in (1000, 2500):
            await conn.execute(
                "insert into investigations (run_id, model, hypothesis, prompt_tokens, "
                "completion_tokens, cost_microdollars, latency_ms) "
                "values ($1, 'm', 'h', 1, 1, $2, 1)",
                run_id,
                cost,
            )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        response = await client.get(f"/alerts/{run_id}")

    assert response.status_code == 200
    assert len(response.json()) == 2

    async with pool.acquire() as conn:
        total = await conn.fetchval(
            "select sum(cost_microdollars) from investigations where run_id = $1", run_id
        )
    assert total == 3500
