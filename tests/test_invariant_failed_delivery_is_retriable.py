"""INVARIANT: a delivery that failed at the model can be retried, and the retry does the work.

Why it matters: on a model failure the API answers `503 + Retry-After`, which is a promise
that trying again is worthwhile. If the retry instead hit the idempotency path and returned
`200 deduplicated` with no investigation, the promise would be false: the alert would sit
stored and never be investigated, and the caller would believe it had been.

The alert row records that the alert *arrived*. It must not be mistaken for "the alert was
investigated". Those are different facts and the schema tracks them separately.

To verify this test really tests something, make the conflict path skip the claim (treat
every conflicting insert as a finished duplicate) and watch it fail.
"""

import uuid

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient

from sentinel.api import app
from sentinel.errors import RetriableError
from sentinel.models import LlmResult


class SwitchableLlm:
    """A fake model that can be told to fail, then told to recover."""

    def __init__(self) -> None:
        self.down = True
        self.calls = 0

    async def __call__(
        self,
        prompt: str,
        *,
        run_id: str,
        system: str | None = None,
        prompt_version: str = "unversioned",
    ) -> LlmResult:
        self.calls += 1
        if self.down:
            raise RetriableError("provider is down")
        return LlmResult(
            model="fake/test-model",
            text="Most likely a downstream dependency timeout.",
            prompt_tokens=42,
            completion_tokens=11,
            cost_microdollars=1234,
            latency_ms=7,
        )


@pytest.fixture
def switchable_llm(monkeypatch: pytest.MonkeyPatch) -> SwitchableLlm:
    llm = SwitchableLlm()
    monkeypatch.setattr("sentinel.api.complete", llm)
    return llm


async def test_retry_after_model_failure_reaches_the_model(
    pool: asyncpg.Pool, switchable_llm: SwitchableLlm
) -> None:
    run_id = uuid.uuid4()
    body = {
        "run_id": str(run_id),
        "source": "prometheus",
        "service": "checkout",
        "severity": "critical",
        "summary": "p99 latency above 2s for 5 minutes",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        # First delivery: the model is down, so the caller is told to retry.
        first = await client.post("/alerts", json=body)
        assert first.status_code == 503

        # The provider recovers. The caller does exactly what Retry-After told it to.
        switchable_llm.down = False
        retry = await client.post("/alerts", json=body)

    assert retry.status_code == 200
    payload = retry.json()
    succeeded = [i for i in payload["investigations"] if i["outcome"] == "ok"]
    assert len(succeeded) == 1, (
        "the retry returned 200 but no successful investigation: the alert was stored and "
        "then treated as already handled, so the model was never asked"
    )
    # The failed first attempt is part of the ledger too: it happened, and it is not erased
    # by the retry that followed.
    assert [i["outcome"] for i in payload["investigations"]] == ["failed", "ok"]
    assert switchable_llm.calls == 2, "the retry never reached the model"
    assert payload["deduplicated"] is False, "this delivery did new work; it is not a duplicate"

    async with pool.acquire() as conn:
        alerts = await conn.fetchval("select count(*) from alerts where run_id = $1", run_id)
        ok = await conn.fetchval(
            "select count(*) from investigations where run_id = $1 and outcome = 'ok'", run_id
        )
    assert alerts == 1, "a retry must not create a second alert"
    assert ok == 1


async def test_concurrent_duplicate_delivery_calls_the_model_once(
    pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two deliveries racing on one alert must not both pay for the model.

    The claim is what prevents it: the second delivery arrives while the first is mid-call,
    must see 'investigating', and must get back an honest "being handled" without calling
    the model. To verify this really tests something, make CLAIM_ALERT claim regardless of
    status and watch the model get called twice.
    """
    import asyncio

    run_id = uuid.uuid4()
    started = asyncio.Event()
    release = asyncio.Event()
    calls: list[str] = []

    async def _slow(
        prompt: str,
        *,
        run_id: str,
        system: str | None = None,
        prompt_version: str = "unversioned",
    ) -> LlmResult:
        calls.append(run_id)
        started.set()
        await release.wait()
        return LlmResult(
            model="fake/test-model",
            text="slow answer",
            prompt_tokens=1,
            completion_tokens=1,
            cost_microdollars=10,
            latency_ms=1,
        )

    monkeypatch.setattr("sentinel.api.complete", _slow)
    body = {
        "run_id": str(run_id),
        "source": "alertmanager",
        "service": "cart",
        "severity": "warning",
        "summary": "error rate 4% over 10m",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = asyncio.create_task(client.post("/alerts", json=body))
        try:
            await asyncio.wait_for(started.wait(), timeout=5)

            # The first request is parked inside the model call, holding the claim. If the
            # guard is broken the second one also reaches the model and parks there too, so
            # let it go after a short wait: the failure should be the assertion below, not
            # a hung pool at teardown.
            second_task = asyncio.create_task(client.post("/alerts", json=body))
            await asyncio.wait({second_task}, timeout=2)
            release.set()
            second = await asyncio.wait_for(second_task, timeout=5)
            finished = await asyncio.wait_for(first, timeout=5)
        finally:
            release.set()

    assert len(calls) == 1, f"the model was called {len(calls)} times for one alert"
    assert second.status_code == 200
    assert second.json()["deduplicated"] is True
    assert second.json()["status"] == "investigating"
    assert second.json()["investigations"] == []
    assert finished.status_code == 200
    assert finished.json()["status"] == "investigated"
