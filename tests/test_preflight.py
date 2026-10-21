"""INVARIANT: preflight cannot pass while checking nothing, when told not to.

Why it matters: preflight exists because a dead model name shipped (D-005). Its original
design treats "could not check" as SKIP and exits 0 -- honest for a developer without a key,
but in CI it means a clean checkout with no credentials runs the whole gate, prints two
SKIPs, and goes green having verified nothing. That is the scenario the check was built for.

`--strict` closes it: in strict mode a check that could not run is a failure, so a green
result means the models were actually asked about, not merely not contradicted.

To verify these tests really test something, make strict mode ignore SKIP and watch them fail.
"""

from collections.abc import Iterator

import pytest

from sentinel import preflight
from sentinel.config import get_settings


@pytest.fixture(autouse=True)
def _pinned_models(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SENTINEL_PRIMARY_MODEL", "groq/openai/gpt-oss-120b")
    monkeypatch.setenv("SENTINEL_FALLBACK_MODEL", "ollama/llama3.2")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _verdicts(
    monkeypatch: pytest.MonkeyPatch,
    primary: tuple[bool | None, str],
    fallback: tuple[bool | None, str],
) -> None:
    async def _check(model: str) -> tuple[bool | None, str]:
        return primary if model.startswith("groq/") else fallback

    monkeypatch.setattr("sentinel.preflight.check", _check)


async def test_all_models_present_passes_in_both_modes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _verdicts(monkeypatch, (True, "listed"), (True, "present"))
    assert await preflight._main(strict=False) == 0
    assert await preflight._main(strict=True) == 0


async def test_a_check_that_could_not_run_passes_by_default_but_fails_when_strict(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _verdicts(monkeypatch, (None, "key unset"), (None, "Ollama unreachable"))

    assert await preflight._main(strict=False) == 0, "a developer without a key is not blocked"

    capsys.readouterr()
    assert await preflight._main(strict=True) == 1, (
        "strict mode passed although neither model was actually checked"
    )
    assert "strict" in capsys.readouterr().out.lower()


async def test_a_missing_model_fails_in_both_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    _verdicts(monkeypatch, (False, "NOT listed"), (True, "present"))
    assert await preflight._main(strict=False) == 1
    assert await preflight._main(strict=True) == 1


async def test_without_an_api_key_a_hosted_model_is_skipped_not_failed_and_never_fetched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The clean-clone fact. With no key there is nothing to ask the provider with, so the
    answer is "cannot check" (None) -- not a pass, not a failure, and no network call."""
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    def _no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("preflight made a network call without an API key")

    monkeypatch.setattr("sentinel.preflight.httpx.AsyncClient", _no_network)

    assert await preflight._hosted_has("groq", "openai/gpt-oss-120b") is None
    exists, detail = await preflight.check("groq/openai/gpt-oss-120b")
    assert exists is None
    assert "key" in detail.lower()
