"""INVARIANT: an alert's identity comes from the alert, not from the sender cooperating.

Why it matters: the idempotency test passes a `run_id`, but real alert sources do not.
Alertmanager sends a `fingerprint` (a stable hash of the alert's labels) and `startsAt` (when
this firing began), and repeats the same notification on its repeat interval. If identity
depended on the caller inventing a UUID, every real redelivery would get a fresh id and open
a duplicate incident -- the exact failure idempotency exists to prevent, invisible because
the test supplied the one thing real senders never do.

Identity is (source, fingerprint, starts_at):
  - the same firing, redelivered      -> same incident
  - the same alert firing again later -> a NEW incident (different starts_at)
  - an explicit run_id                -> wins, always
  - none of the above                 -> cannot be deduplicated, and says so

To verify this test really tests something, make AlertIn ignore fingerprint and starts_at
(always generate a random run_id) and watch it fail.
"""

import uuid

import asyncpg
from httpx import ASGITransport, AsyncClient

from sentinel.api import app


def _alertmanager_style(**overrides: str) -> dict[str, str]:
    """No run_id: this is what a real sender looks like."""
    body = {
        "source": "alertmanager",
        "service": "cart",
        "severity": "warning",
        "summary": "error rate 4% over 10m",
        "fingerprint": "c4f1a8e29b7d3a10",
        "starts_at": "2026-10-21T04:00:00+00:00",
    }
    body.update(overrides)
    return body


async def test_same_firing_redelivered_without_run_id_is_one_incident(
    pool: asyncpg.Pool, fake_llm: list[dict[str, str]]
) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post("/alerts", json=_alertmanager_style())
        # Alertmanager re-sends the same firing on its repeat interval.
        second = await client.post("/alerts", json=_alertmanager_style())

    assert first.status_code == second.status_code == 200
    assert first.json()["run_id"] == second.json()["run_id"], (
        "the same firing got two identities: without a sender-supplied run_id, every "
        "redelivery opens a duplicate incident"
    )
    assert second.json()["deduplicated"] is True
    assert len(fake_llm) == 1, f"model called {len(fake_llm)} times for one firing"

    async with pool.acquire() as conn:
        assert await conn.fetchval("select count(*) from alerts") == 1


async def test_same_alert_firing_again_later_is_a_new_incident(
    pool: asyncpg.Pool, fake_llm: list[dict[str, str]]
) -> None:
    """Identity must not swallow a recurrence: next week's outage is not last week's."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        monday = await client.post("/alerts", json=_alertmanager_style())
        friday = await client.post(
            "/alerts", json=_alertmanager_style(starts_at="2026-10-23T09:30:00+00:00")
        )

    assert monday.json()["run_id"] != friday.json()["run_id"]
    assert friday.json()["deduplicated"] is False
    assert len(fake_llm) == 2


async def test_equivalent_timestamps_collapse_to_one_identity(
    pool: asyncpg.Pool, fake_llm: list[dict[str, str]]
) -> None:
    """The same instant written two ways is the same firing."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        utc = await client.post(
            "/alerts", json=_alertmanager_style(starts_at="2026-10-21T04:00:00Z")
        )
        offset = await client.post(
            "/alerts", json=_alertmanager_style(starts_at="2026-10-20T21:00:00-07:00")
        )

    assert utc.json()["run_id"] == offset.json()["run_id"]
    assert len(fake_llm) == 1


async def test_different_sources_with_one_fingerprint_are_different_incidents(
    pool: asyncpg.Pool, fake_llm: list[dict[str, str]]
) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        a = await client.post("/alerts", json=_alertmanager_style(source="alertmanager"))
        b = await client.post("/alerts", json=_alertmanager_style(source="grafana"))

    assert a.json()["run_id"] != b.json()["run_id"]
    assert len(fake_llm) == 2


async def test_explicit_run_id_wins_over_derived_identity(
    pool: asyncpg.Pool, fake_llm: list[dict[str, str]]
) -> None:
    chosen = uuid.uuid4()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        response = await client.post(
            "/alerts", json={**_alertmanager_style(), "run_id": str(chosen)}
        )

    assert response.json()["run_id"] == str(chosen)


async def test_alert_with_no_identity_at_all_cannot_be_deduplicated(
    pool: asyncpg.Pool, fake_llm: list[dict[str, str]]
) -> None:
    """The documented limit. With nothing to key on, two identical bodies are two incidents.

    Guessing (say, hashing the summary) would be worse: it would silently merge a recurrence
    into last week's incident. Refusing to guess, and saying so, is the honest behaviour.
    """
    body = {
        "source": "curl",
        "service": "cart",
        "severity": "info",
        "summary": "no fingerprint, no start time, no run_id",
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post("/alerts", json=body)
        second = await client.post("/alerts", json=body)

    assert first.json()["run_id"] != second.json()["run_id"]
    assert len(fake_llm) == 2
