"""INVARIANT: the ledger never reports a cost it does not know, and never loses an attempt.

Why it matters: cost per incident is a headline number, and M9's per-incident budget ceiling
is enforced from it. Three quiet failures would corrupt it:

  1. `_extract_cost` returned 0 on any error. "We could not tell what this cost" and "this
     was free" became the same number, so a model with no price entry looked like a free
     one and every budget built on the total undercounted.
  2. A failed call left no row, although `queries.py` claimed failed attempts "must still
     appear in the ledger".
  3. An empty or truncated completion was stored as a success. Reasoning models spend
     completion tokens thinking (36 of 46 in a recorded call), so a small `max_tokens` can
     yield an empty answer that looks like a hypothesis.

Free is a fact (a local model); unknown is a gap. They are different values.

To verify these tests really test something, make `_extract_cost` return 0 again when it
cannot tell, and make the handler skip recording a failed attempt, and watch them fail.
"""

import uuid
from collections.abc import Iterator

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient

from sentinel.api import app
from sentinel.config import get_settings
from sentinel.errors import RetriableError, TerminalError
from sentinel.llm import complete
from sentinel.models import LlmResult
from tests import recorded


@pytest.fixture(autouse=True)
def _pinned_models(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Tests state which models they assume, rather than inheriting the developer's .env."""
    monkeypatch.setenv("SENTINEL_PRIMARY_MODEL", "groq/openai/gpt-oss-120b")
    monkeypatch.setenv("SENTINEL_FALLBACK_MODEL", "ollama/llama3.2")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _answering(monkeypatch: pytest.MonkeyPatch, response: object) -> None:
    async def _acompletion(*args: object, **kwargs: object) -> object:
        return response

    monkeypatch.setattr("sentinel.llm.litellm.acompletion", _acompletion)


# -- cost ---------------------------------------------------------------------------------


async def test_hosted_call_with_a_price_has_a_real_nonzero_cost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answering(monkeypatch, recorded.groq_primary())
    result = await complete("x", run_id=str(uuid.uuid4()))
    assert result.cost_microdollars == 39  # 3.915e-05 USD, rounded to whole microdollars
    assert result.cost_source == "litellm"


async def test_local_model_is_free_and_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    _answering(monkeypatch, recorded.ollama_fallback())
    result = await complete("x", run_id=str(uuid.uuid4()))
    assert result.cost_microdollars == 0
    assert result.cost_source == "local"


async def test_unknown_cost_is_not_reported_as_free(monkeypatch: pytest.MonkeyPatch) -> None:
    _answering(monkeypatch, recorded.no_cost_information())

    def _no_price(*args: object, **kwargs: object) -> float:
        raise ValueError("this model isn't mapped yet")

    monkeypatch.setattr("sentinel.llm.litellm.completion_cost", _no_price)

    result = await complete("x", run_id=str(uuid.uuid4()))
    assert result.cost_microdollars is None, (
        "cost could not be determined but was recorded as a number: unknown and free "
        "became the same value"
    )
    assert result.cost_source == "unknown"


async def test_unknown_cost_is_visible_in_the_run_total(
    pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The total must say how much of it is a gap, not present a floor as the answer."""

    async def _unpriced(
        prompt: str,
        *,
        run_id: str,
        system: str | None = None,
        prompt_version: str = "unversioned",
    ) -> LlmResult:
        return LlmResult(
            model="some-new-model",
            text="a hypothesis",
            prompt_tokens=10,
            completion_tokens=10,
            cost_microdollars=None,
            cost_source="unknown",
            latency_ms=5,
        )

    monkeypatch.setattr("sentinel.api.complete", _unpriced)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        response = await client.post(
            "/alerts",
            json={"run_id": str(uuid.uuid4()), "source": "x", "service": "s", "summary": "s"},
        )

    payload = response.json()
    assert response.status_code == 200
    assert payload["unknown_cost_calls"] == 1
    assert payload["investigations"][0]["cost_microdollars"] is None
    assert payload["investigations"][0]["cost_source"] == "unknown"


# -- completions that are not answers -------------------------------------------------------


async def test_empty_completion_from_token_exhaustion_is_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """finish_reason=length with no text: the reasoning ate the budget. Retrying changes
    nothing, so it must not invite a retry."""
    _answering(monkeypatch, recorded.groq_primary(content="", finish_reason="length"))
    with pytest.raises(TerminalError, match="max_tokens"):
        await complete("x", run_id=str(uuid.uuid4()))


async def test_empty_completion_for_another_reason_is_retriable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answering(monkeypatch, recorded.groq_primary(content=None, finish_reason="stop"))
    with pytest.raises(RetriableError):
        await complete("x", run_id=str(uuid.uuid4()))


async def test_truncated_but_nonempty_completion_is_kept_and_flagged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answering(
        monkeypatch, recorded.groq_primary(content="The likely cause is", finish_reason="length")
    )
    result = await complete("x", run_id=str(uuid.uuid4()))
    assert result.text == "The likely cause is"
    assert result.finish_reason == "length"


# -- failed attempts are in the ledger ------------------------------------------------------


async def test_a_failed_model_call_leaves_a_row_in_the_ledger(
    pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _down(*args: object, **kwargs: object) -> None:
        raise RetriableError("provider is down")

    monkeypatch.setattr("sentinel.api.complete", _down)
    run_id = uuid.uuid4()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        failed = await client.post(
            "/alerts",
            json={"run_id": str(run_id), "source": "x", "service": "s", "summary": "s"},
        )
    assert failed.status_code == 503

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "select outcome, error, cost_microdollars, cost_source from investigations "
            "where run_id = $1",
            run_id,
        )
    assert len(rows) == 1, "a failed attempt left no record: the ledger has a hole"
    assert rows[0]["outcome"] == "failed"
    assert "provider is down" in rows[0]["error"]
    assert rows[0]["cost_microdollars"] is None
    assert rows[0]["cost_source"] == "unknown"
