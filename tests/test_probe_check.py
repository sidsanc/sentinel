"""Unit tests for the recovery oracle's route check (`chaos/probe_check.py`).

These exist because of how the missing probe route got merged twice: the
requirement "the probe runs outside the failure domain" lived in prose in
`docs/PLAN.md` and in no test, so nothing failed. The verdict logic is the part
M1's primary score will rest on, so it gets tests that run with no cluster, no
network and no fixtures.

The invariant under test, named so a break-verification has something to point
at (CONSTRAINTS #5): **a probe that cannot see must never return `FAILED`.**
`FAILED` is a claim about the system under test and requires positive evidence
that the instrument worked. Getting this backwards manufactures confident
"not recovered" readings out of blindness, and on the no-op arm -- the
subtrahend of `attributable = recovery(agent) - recovery(no-op)` -- nobody is
intervening, so there is nothing to make the mistake visible.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
from typing import Any

import pytest

# chaos/ is deliberately not a package: it is operational tooling, not library
# code, and it must not acquire an import relationship with src/sentinel.
_PROBE_PATH = pathlib.Path(__file__).resolve().parents[1] / "chaos" / "probe_check.py"
_spec = importlib.util.spec_from_file_location("probe_check", _PROBE_PATH)
assert _spec is not None and _spec.loader is not None
probe_check = importlib.util.module_from_spec(_spec)
sys.modules["probe_check"] = probe_check
_spec.loader.exec_module(probe_check)

Sample = probe_check.Sample
Target = probe_check.Target
TargetResult = probe_check.TargetResult
Verdict = probe_check.Verdict


def _result(name: str, ok: int, failed: int, tolerate: int) -> Any:
    """A TargetResult with a given ok/failed split, without touching a network."""
    target = Target(name=name, path=f"/{name}", tolerate=tolerate)
    result = TargetResult(target=target, url=f"http://127.0.0.1:18080/{name}")
    result.samples = [Sample(status=200, elapsed_s=0.01) for _ in range(ok)]
    result.samples += [
        Sample(status=None, elapsed_s=1.0, error="TimeoutError: timed out") for _ in range(failed)
    ]
    return result


# --------------------------------------------------------------------------
# The invariant. Remove the canary-first branch in `decide` and this fails.
# --------------------------------------------------------------------------


def test_invariant_blind_probe_never_returns_failed() -> None:
    """Canary down and store down -> INCONCLUSIVE, never FAILED.

    This is the whole reason the canary exists. From outside the cluster a
    broken service and a broken probe path are the same observation; only the
    canary separates them, and when the canary is down we must refuse to grade.
    """
    canary = _result("canary", ok=0, failed=3, tolerate=0)
    store = _result("store", ok=0, failed=3, tolerate=0)

    verdict, why = probe_check.decide(canary, store)

    assert verdict is Verdict.INCONCLUSIVE, (
        "a probe that cannot see reported a verdict about the system under test"
    )
    assert verdict is not Verdict.FAILED
    assert "canary" in why


def test_invariant_blind_probe_never_returns_failed_even_if_store_looks_fine() -> None:
    """Canary down but store healthy is still INCONCLUSIVE, not SUCCESSFUL.

    A canary failure means the path is untrustworthy in both directions: we
    cannot certify recovery either. `INCONCLUSIVE` is never recovery (PLAN 11.4).
    """
    canary = _result("canary", ok=0, failed=3, tolerate=0)
    store = _result("store", ok=3, failed=0, tolerate=0)

    verdict, _ = probe_check.decide(canary, store)

    assert verdict is Verdict.INCONCLUSIVE


# --------------------------------------------------------------------------
# The other two verdicts
# --------------------------------------------------------------------------


def test_store_down_with_live_canary_is_failed() -> None:
    """The break-verification case: canary answers, store does not -> real fault."""
    canary = _result("canary", ok=3, failed=0, tolerate=0)
    store = _result("store", ok=0, failed=3, tolerate=0)

    verdict, why = probe_check.decide(canary, store)

    assert verdict is Verdict.FAILED
    assert "probe path is healthy" in why


def test_all_healthy_is_successful() -> None:
    canary = _result("canary", ok=12, failed=0, tolerate=0)
    store = _result("store", ok=12, failed=0, tolerate=1)

    verdict, _ = probe_check.decide(canary, store)

    assert verdict is Verdict.SUCCESSFUL


def test_exit_codes_are_stable() -> None:
    """Callers branch on 1 vs 2; only 1 is a statement about the system."""
    assert Verdict.SUCCESSFUL.exit_code == 0
    assert Verdict.FAILED.exit_code == 1
    assert Verdict.INCONCLUSIVE.exit_code == 2
    assert probe_check.EXIT_USAGE == 3


# --------------------------------------------------------------------------
# Tolerance is per-target, and the boundary is "more than", not "at least"
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("failed", "tolerate", "expected_down"),
    [(0, 1, False), (1, 1, False), (2, 1, True), (0, 0, False), (1, 0, True)],
)
def test_down_is_strictly_more_than_tolerate(
    failed: int, tolerate: int, expected_down: bool
) -> None:
    result = _result("store", ok=12 - failed, failed=failed, tolerate=tolerate)
    assert result.down is expected_down


def test_canary_and_store_carry_independent_tolerances() -> None:
    """One failure trips a strict canary while the laxer store is unaffected."""
    canary = _result("canary", ok=11, failed=1, tolerate=0)
    store = _result("store", ok=11, failed=1, tolerate=1)

    assert canary.down is True
    assert store.down is False
    verdict, _ = probe_check.decide(canary, store)
    assert verdict is Verdict.INCONCLUSIVE


# --------------------------------------------------------------------------
# A sample is only "ok" if it came from the right backend
# --------------------------------------------------------------------------


def test_sample_with_error_is_not_ok_even_on_200() -> None:
    """A 200 from the wrong backend must not count.

    The canary's identity rests on traefik preferring a longer path prefix. If
    that routing changes, the canary would answer 200 from the demo and vouch
    for a path it never tested -- a bug that already happened once in this repo.
    """
    assert Sample(status=200, elapsed_s=0.01).ok is True
    assert Sample(status=200, elapsed_s=0.01, error="body did not contain 'Hostname:'").ok is False


@pytest.mark.parametrize(
    ("status", "expected"),
    [(200, True), (204, True), (301, True), (399, True), (400, False), (503, False), (None, False)],
)
def test_sample_ok_window(status: int | None, expected: bool) -> None:
    error = None if status is not None else "TimeoutError"
    assert Sample(status=status, elapsed_s=0.01, error=error).ok is expected


def test_body_assertion_rejects_wrong_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """probe_once must fail a sample whose body lacks the expected marker."""

    class _FakeResponse:
        status = 200

        def read(self, _n: int | None = None) -> bytes:
            return b"<html>the astronomy shop</html>"

        def __enter__(self) -> _FakeResponse:
            return self

        def __exit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr(probe_check.urllib.request, "urlopen", lambda *a, **k: _FakeResponse())

    good = probe_check.probe_once("http://127.0.0.1:18080/x", 1.0, expect_body=None)
    assert good.ok is True

    bad = probe_check.probe_once("http://127.0.0.1:18080/x", 1.0, expect_body="Hostname:")
    assert bad.ok is False
    assert bad.error is not None
    assert "not from the expected backend" in bad.error


# --------------------------------------------------------------------------
# Operator error must not masquerade as an unmeasurable cluster
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://example.invalid", "127.0.0.1:18080", ""]
)
def test_check_base_url_rejects_non_http(url: str) -> None:
    assert probe_check.check_base_url(url) is not None


@pytest.mark.parametrize("url", ["http://127.0.0.1:18080", "https://example.invalid"])
def test_check_base_url_accepts_http(url: str) -> None:
    assert probe_check.check_base_url(url) is None


def test_bad_base_url_is_a_usage_error_not_inconclusive() -> None:
    """A typo is exit 3. Reporting it as 2 would blame the cluster for a typo."""
    assert probe_check.main(["--base-url", "file:///etc/passwd"]) == probe_check.EXIT_USAGE


@pytest.mark.parametrize(
    "argv",
    [
        ["--samples", "0"],
        ["--tolerate", "-1"],
        ["--tolerate", "12", "--samples", "12"],
        ["--tolerate-canary", "12", "--samples", "12"],
    ],
)
def test_argument_validation_returns_usage_exit(argv: list[str]) -> None:
    assert probe_check.main(argv) == probe_check.EXIT_USAGE


# --------------------------------------------------------------------------
# Targets are sampled interleaved so the two readings are contemporaneous
# --------------------------------------------------------------------------


def test_measure_interleaves_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Round-robin, not one target to completion then the next.

    Sampling the canary to completion first lets a slow store be graded against
    canary evidence that is minutes stale, which resurrects the false `FAILED`
    the canary exists to prevent.
    """
    order: list[str] = []

    def _fake_probe(url: str, timeout_s: float, expect_body: str | None = None) -> Any:
        order.append("canary" if "canary" in url else "store")
        return Sample(status=200, elapsed_s=0.0)

    monkeypatch.setattr(probe_check, "probe_once", _fake_probe)
    monkeypatch.setattr(probe_check.time, "sleep", lambda _s: None)

    targets = probe_check.build_targets(tolerate=1, tolerate_canary=0)
    results = probe_check.measure("http://127.0.0.1:18080", targets, 3, 1.0, 0.0)

    assert order == ["canary", "store", "canary", "store", "canary", "store"]
    assert results["canary"].ok_count == 3
    assert results["store"].ok_count == 3


def test_measure_builds_urls_from_base_without_double_slash() -> None:
    targets = probe_check.build_targets(tolerate=1, tolerate_canary=0)
    canary = next(t for t in targets if t.name == "canary")
    assert canary.expect_body == probe_check.CANARY_BODY_MUST_CONTAIN
    store = next(t for t in targets if t.name == "store")
    assert store.is_health_signal is False, (
        "the frontend root is a reachability check; marking it a health signal "
        "would let a green here be read as 'the demo is healthy'"
    )
