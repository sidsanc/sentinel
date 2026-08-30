"""FAILURE INJECTION: an untyped exception from the model layer must not become a 500.

This test exists because of a real bug found on the first live run of M0.

LiteLLM's fallback machinery, when *every* fallback has failed, does not re-raise the
underlying typed provider exception. It raises a bare `Exception` with the last error
embedded in the message. Our handlers caught only the typed provider exceptions, so the
bare one sailed past both and surfaced as `500 Internal Server Error` — which tells the
caller nothing about whether retrying is worth it.

The contract this pins down: `llm.complete` converts *every* failure into either
RetriableError or TerminalError. Nothing else escapes it.
"""

import uuid

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient

from sentinel.api import app
from sentinel.errors import RetriableError, TerminalError
from sentinel.llm import complete

_BODY = {
    "source": "prometheus",
    "service": "checkout",
    "severity": "critical",
    "summary": "p99 latency above 2s",
}


@pytest.mark.parametrize(
    ("message", "expected_status"),
    [
        # Connection failures are transient -> tell the caller to retry.
        (
            "litellm.APIConnectionError: OllamaException - Cannot connect to host "
            "localhost:11434. All fallback attempts failed.",
            503,
        ),
        # A bad key will fail identically forever -> do not invite a retry.
        (
            "litellm.AuthenticationError: invalid api key. All fallback attempts failed.",
            502,
        ),
    ],
)
async def test_untyped_provider_exception_is_classified(
    pool: asyncpg.Pool,
    monkeypatch: pytest.MonkeyPatch,
    message: str,
    expected_status: int,
) -> None:
    async def _bare_exception(*args: object, **kwargs: object) -> None:
        raise Exception(message)

    monkeypatch.setattr("sentinel.llm.litellm.acompletion", _bare_exception)

    run_id = uuid.uuid4()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        response = await client.post("/alerts", json={**_BODY, "run_id": str(run_id)})

    assert response.status_code == expected_status, (
        f"a bare provider Exception produced {response.status_code}; "
        "it must be classified as retriable (503) or terminal (502), never 500"
    )

    # And the alert is still stored, because invariant 1 does not care how we failed.
    async with pool.acquire() as conn:
        stored = await conn.fetchval("select count(*) from alerts where run_id = $1", run_id)
    assert stored == 1


async def test_complete_never_raises_a_raw_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    """Direct test of the boundary contract, independent of the HTTP layer."""

    async def _bare_exception(*args: object, **kwargs: object) -> None:
        raise Exception("something nobody anticipated")

    monkeypatch.setattr("sentinel.llm.litellm.acompletion", _bare_exception)

    with pytest.raises((RetriableError, TerminalError)):
        await complete("anything", run_id=str(uuid.uuid4()))
