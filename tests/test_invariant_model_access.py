"""SPEC INVARIANTS 4 and 5: all model access goes through `llm.complete`, and every call is
bounded.

CLAUDE.md says each SPEC invariant "maps to a `test_invariant_*` test". Until this file, 4
and 5 did not, so two of the five rules the whole system rests on were enforced by nothing
but a comment. They are the ones that cost money and hang workers.

  4. No provider SDK is imported outside `llm.py`. Every other module reaches a model only
     through `complete()`, where bounds, fallback, cost capture and tracing happen once.
  5. Every model call carries both `max_tokens` and a timeout, and a fallback. An unbounded
     generation is a bug; so is an unbounded wait.

To verify these tests really test something: add `import litellm` to api.py (4), and delete
the `max_tokens=` or `timeout=` argument from the call in llm.py (5).
"""

import ast
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from sentinel.config import get_settings
from sentinel.llm import complete
from tests import recorded

SRC = Path(__file__).resolve().parents[1] / "src" / "sentinel"

# Anything that would let a module talk to a model without going through complete().
_PROVIDER_SDKS = {
    "litellm",
    "openai",
    "anthropic",
    "groq",
    "cohere",
    "mistralai",
    "together",
    "ollama",
    "vertexai",
    "boto3",
}


def _imported_roots(path: Path) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_the_scanner_finds_the_sdk_where_it_is_supposed_to_be() -> None:
    """Without this the test below could pass by scanning nothing."""
    assert "litellm" in _imported_roots(SRC / "llm.py")
    assert len(list(SRC.glob("*.py"))) >= 8


def test_no_provider_sdk_is_imported_outside_llm_py() -> None:
    offenders = {
        path.name: sorted(_imported_roots(path) & _PROVIDER_SDKS)
        for path in sorted(SRC.glob("*.py"))
        if path.name != "llm.py" and _imported_roots(path) & _PROVIDER_SDKS
    }
    assert not offenders, (
        f"provider SDK imported outside llm.py: {offenders}. Every model call must go "
        "through llm.complete() so bounds, fallback, cost capture and tracing apply once."
    )


@pytest.fixture(autouse=True)
def _pinned_models(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SENTINEL_PRIMARY_MODEL", "groq/openai/gpt-oss-120b")
    monkeypatch.setenv("SENTINEL_FALLBACK_MODEL", "ollama/llama3.2")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_every_model_call_is_bounded_and_has_a_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    async def _acompletion(*args: object, **kwargs: object) -> object:
        seen.update(kwargs)
        return recorded.groq_primary()

    monkeypatch.setattr("sentinel.llm.litellm.acompletion", _acompletion)
    await complete("x", run_id=str(uuid.uuid4()))

    settings = get_settings()
    assert seen.get("max_tokens") == settings.max_tokens, "the call has no output bound"
    assert isinstance(seen["max_tokens"], int) and seen["max_tokens"] > 0
    assert seen.get("timeout") == settings.model_timeout_s, "the call has no timeout"
    assert isinstance(seen["timeout"], float) and seen["timeout"] > 0
    assert seen.get("fallbacks") == [settings.fallback_model], "the call has no fallback"


def test_the_configured_bounds_are_positive_by_default() -> None:
    """A default of 0 or None would make 'bounded' mean nothing."""
    settings = get_settings()
    assert settings.max_tokens > 0
    assert settings.model_timeout_s > 0
