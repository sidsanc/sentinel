"""INVARIANT: a database connection is never held while waiting on a model.

Why it matters: a model call takes anywhere from under a second to the better part of a
minute (the local fallback measured 39 s). The pool has 10 connections. If each in-flight
alert holds one across the call, the eleventh concurrent alert waits for a connection that
is itself waiting on a model, and the whole service stalls on the database while the
database is idle. The M10 load test runs 20 concurrent incidents.

Two checks, because they fail differently:

  - no connection is busy at the moment the model is being called, and
  - more alerts than the pool can hold can be inside the model call at once.

To verify this test really tests something, move the model call back inside the
`async with db.acquire()` block in api.py and watch both fail.
"""

import asyncio
import uuid

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient

from sentinel import db
from sentinel.api import app
from sentinel.models import LlmResult

_RESULT = LlmResult(
    model="fake/test-model",
    text="slow answer",
    prompt_tokens=1,
    completion_tokens=1,
    cost_microdollars=10,
    latency_ms=1,
)


def _body() -> dict[str, str]:
    return {
        "run_id": str(uuid.uuid4()),
        "source": "prometheus",
        "service": "checkout",
        "severity": "critical",
        "summary": "p99 latency above 2s for 5 minutes",
    }


async def test_no_connection_is_busy_while_the_model_is_called(
    pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    busy_during_call: list[int] = []

    async def _fake(
        prompt: str,
        *,
        run_id: str,
        system: str | None = None,
        prompt_version: str = "unversioned",
    ) -> LlmResult:
        p = db.get_pool()
        busy_during_call.append(p.get_size() - p.get_idle_size())
        return _RESULT

    monkeypatch.setattr("sentinel.api.complete", _fake)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        response = await client.post("/alerts", json=_body())

    assert response.status_code == 200
    assert busy_during_call == [0], (
        f"{busy_during_call[0]} connection(s) were held while the model was being called; "
        "a slow model would starve the pool"
    )


async def test_more_alerts_than_the_pool_can_hold_are_in_the_model_at_once(
    pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    in_flight = 0
    peak = 0
    target = pool.get_max_size() + 15
    reached = asyncio.Event()

    async def _fake(
        prompt: str,
        *,
        run_id: str,
        system: str | None = None,
        prompt_version: str = "unversioned",
    ) -> LlmResult:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        if in_flight >= target:
            reached.set()
        try:
            # Wait for everyone to arrive. If the pool is the bottleneck they never will,
            # so give up after a moment: the failure should be the assertion below, not a
            # hung teardown.
            await asyncio.wait_for(reached.wait(), timeout=3)
        except TimeoutError:
            pass
        finally:
            in_flight -= 1
        return _RESULT

    monkeypatch.setattr("sentinel.api.complete", _fake)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        responses = await asyncio.gather(
            *(client.post("/alerts", json=_body()) for _ in range(target))
        )

    assert all(r.status_code == 200 for r in responses)
    assert peak >= target, (
        f"only {peak} of {target} alerts were inside the model call at once with a pool of "
        f"{pool.get_max_size()}: the database pool is the concurrency limit, not the model"
    )
