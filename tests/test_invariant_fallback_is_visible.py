"""INVARIANT: when the fallback answers, the system says so -- on the span, in the log, in
the response, and in the ledger.

Why it matters: this is the failure the project was bitten by (D-005). A dead primary is
invisible from outside: the fallback absorbs it and the request still returns 200. The only
signal was the `model` field, and that is ambiguous -- the Groq primary reports
"openai/gpt-oss-120b" while the request said "groq/openai/gpt-oss-120b", so requested and
answered *always* differ by a prefix even when nothing is wrong. "Compare them" cannot
distinguish a healthy primary from a dead one.

So it is an explicit boolean, decided from the shapes LiteLLM really returns
(tests/recorded.py), and it must be queryable afterwards: a rate you can compute is a rate
you can alert on.

To verify these tests really test something, make `_fallback_used` always return False and
watch them fail.
"""

import uuid
from collections.abc import Iterator

import asyncpg
import pytest
import structlog
from httpx import ASGITransport, AsyncClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from sentinel.api import app
from sentinel.config import get_settings
from sentinel.llm import complete
from tests import recorded


@pytest.fixture(autouse=True)
def _pinned_models(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SENTINEL_PRIMARY_MODEL", "groq/openai/gpt-oss-120b")
    monkeypatch.setenv("SENTINEL_FALLBACK_MODEL", "ollama/llama3.2")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    """Capture real spans without touching the process-wide tracer provider."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr("sentinel.llm.get_tracer", lambda: provider.get_tracer("test"))
    return exporter


def _answering(monkeypatch: pytest.MonkeyPatch, response: object) -> None:
    async def _acompletion(*args: object, **kwargs: object) -> object:
        return response

    monkeypatch.setattr("sentinel.llm.litellm.acompletion", _acompletion)


async def test_healthy_primary_is_not_reported_as_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The prefix-stripping case: the model name differs from the request and is fine."""
    _answering(monkeypatch, recorded.groq_primary())
    result = await complete("x", run_id=str(uuid.uuid4()))
    assert result.fallback_used is False, (
        "a healthy primary was reported as the fallback just because its response model "
        "omits the provider prefix the request carried"
    )


async def test_fallback_answer_is_reported_as_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    _answering(monkeypatch, recorded.ollama_fallback())
    result = await complete("x", run_id=str(uuid.uuid4()))
    assert result.fallback_used is True


async def test_cross_provider_fallback_is_detected_by_provider_when_names_do_not_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The provider signal on its own: the answered name is a dated variant of the configured
    one, so only the provider can say this was the fallback. (Synthetic shape; see
    tests/recorded.py.)"""
    monkeypatch.setenv("SENTINEL_FALLBACK_MODEL", "openai/gpt-4o-mini")
    get_settings.cache_clear()
    _answering(monkeypatch, recorded.synthetic_openai_dated_fallback())

    result = await complete("x", run_id=str(uuid.uuid4()))

    assert result.model == "gpt-4o-mini-2024-07-18"
    assert result.fallback_used is True


async def test_fallback_is_on_the_span_and_in_the_log(
    monkeypatch: pytest.MonkeyPatch, spans: InMemorySpanExporter
) -> None:
    _answering(monkeypatch, recorded.ollama_fallback())
    with structlog.testing.capture_logs() as logs:
        await complete("x", run_id=str(uuid.uuid4()))

    (span,) = spans.get_finished_spans()
    assert span.attributes is not None
    assert span.attributes["sentinel.fallback_used"] is True
    # The requested model stays as recorded: the span shows what was asked AND what answered.
    assert span.attributes["gen_ai.request.model"] == "groq/openai/gpt-oss-120b"
    assert span.attributes["gen_ai.response.model"] == "ollama/llama3.2"

    warnings = [e for e in logs if e["event"] == "llm.fallback"]
    assert len(warnings) == 1, "a fallback answer must be a warning, not a quiet 200"
    assert warnings[0]["log_level"] == "warning"


async def test_primary_answer_has_no_fallback_warning(
    monkeypatch: pytest.MonkeyPatch, spans: InMemorySpanExporter
) -> None:
    _answering(monkeypatch, recorded.groq_primary())
    with structlog.testing.capture_logs() as logs:
        await complete("x", run_id=str(uuid.uuid4()))

    (span,) = spans.get_finished_spans()
    assert span.attributes is not None
    assert span.attributes["sentinel.fallback_used"] is False
    assert not [e for e in logs if e["event"] == "llm.fallback"]


async def test_fallback_survives_into_the_response_and_the_ledger(
    pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Queryable afterwards. A flag that only lives on a span is gone with the trace."""
    _answering(monkeypatch, recorded.ollama_fallback())
    run_id = uuid.uuid4()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        response = await client.post(
            "/alerts",
            json={"run_id": str(run_id), "source": "x", "service": "s", "summary": "s"},
        )

    assert response.status_code == 200
    assert response.json()["investigations"][0]["fallback_used"] is True

    async with pool.acquire() as conn:
        stored = await conn.fetchval(
            "select fallback_used from investigations where run_id = $1", run_id
        )
        rate = await conn.fetchval(
            "select avg((fallback_used)::int)::float8 from investigations where outcome = 'ok'"
        )
    assert stored is True
    assert rate == 1.0, "the share of answers served by the fallback must be computable in SQL"
