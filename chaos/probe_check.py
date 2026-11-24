"""Verify the recovery oracle's route, and demonstrate its three-valued verdict.

This is **not** the oracle. The oracle (M1, still unwritten) drives a synthetic
*checkout transaction* and judges it against written-down SLO thresholds. This
script only answers the question that blocked the oracle: can a process on the
host reach the demo without going through the API server, and can it tell its own
failure apart from the system's?

Why it exists
-------------
D-023 moved the probe outside the system under test's failure domain. Before
2026-11-23 the only host->cluster route was ``kubectl port-forward``, which
proxies through the API server, so an apiserver fault would have reddened the
probe independently of the injected fault. The route is now::

    host:18080 -> k3d serverlb -> traefik -> frontend-proxy -> the demo

That removes the *control plane*. It is not full isolation and this file will not
pretend otherwise: traefik is an in-cluster pod and the probe shares the Docker
network and host kernel with the cluster. What the canary buys is narrower and
checkable: the remaining shared failure modes become explicit ``INCONCLUSIVE``
results instead of silent false ``FAILED`` ones.

The verdict is three-valued (D-026), borrowed from Argo Rollouts because it is
the mature precedent for this loop:

* ``SUCCESSFUL``   -- every target answered within tolerance.
* ``FAILED``       -- the store did not, *and the canary did*, so the fault is real.
* ``INCONCLUSIVE`` -- the canary did not answer either, so we cannot measure.

The canary is what makes the distinction possible. On the no-op arm "the service
is broken" and "my probe path is broken" are the same observation from outside,
and that arm is exactly where a lost reading corrupts
``attributable = recovery(agent) - recovery(no-op)``. ``INCONCLUSIVE`` is never
recovery: the oracle degrades closed (PLAN 11.4).

Two properties this file is careful about, both found in review
---------------------------------------------------------------
1. **The canary asserts its body, not just its status.** Its identity otherwise
   rests entirely on traefik preferring a longer path prefix. That exact bug
   already happened once here: a first "liveness check" was unknowingly
   measuring the demo and would have called a dead probe path healthy. A status
   code cannot tell you *who* answered; ``Hostname:`` from whoami can.
2. **Targets are sampled interleaved, not one after the other.** Measuring all
   the canary samples and then all the store samples means a slow store (up to
   ``samples x timeout`` seconds) gets graded against canary evidence that is
   minutes stale -- so a path that broke *during* the store window still reports
   ``FAILED``. Round-robin keeps both readings contemporaneous.

A verdict is several samples, never one, also per D-026: one failed scrape must
not decide a trial. The sample and tolerance counts here are **defaults for a
route check, not the measured per-class deadlines** M1 owes. The canary
tolerates less than the store by default, because a tolerated canary failure
buys a *more confident* ``FAILED`` and so should be harder to come by.

Usage::

    python chaos/probe_check.py
    python chaos/probe_check.py --samples 20 --tolerate 2 --json

Exit codes: 0 SUCCESSFUL, 1 FAILED, 2 INCONCLUSIVE, 3 usage/internal error.
Standard library only, on purpose: the thing that measures the system under test
should not share a dependency tree with it.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from enum import Enum
from typing import Final

BASE_URL: Final = "http://127.0.0.1:18080"
CANARY_PATH: Final = "/__sentinel_canary__"
STORE_PATH: Final = "/"

# traefik/whoami prints "Hostname: <pod>" as its first line. If the canary path
# is ever mis-routed to the demo, this substring is absent and the canary fails
# closed -- which is the behaviour we want, since a mis-routed canary would
# otherwise vouch for a probe path it never tested.
CANARY_BODY_MUST_CONTAIN: Final = "Hostname:"

# Route-check defaults. The scored oracle's values are measured per fault class
# (D-023/D-026) and do not come from here.
DEFAULT_SAMPLES: Final = 12
DEFAULT_TOLERATE: Final = 1
DEFAULT_TOLERATE_CANARY: Final = 0
DEFAULT_TIMEOUT_S: Final = 10.0
DEFAULT_INTERVAL_S: Final = 0.25

MAX_BODY_BYTES: Final = 64 * 1024


class Verdict(Enum):
    """Three-valued, per D-026. The names match Argo Rollouts' phases."""

    SUCCESSFUL = "SUCCESSFUL"
    FAILED = "FAILED"
    INCONCLUSIVE = "INCONCLUSIVE"

    @property
    def exit_code(self) -> int:
        return {"SUCCESSFUL": 0, "FAILED": 1, "INCONCLUSIVE": 2}[self.value]


EXIT_USAGE: Final = 3


@dataclass(frozen=True)
class Target:
    """One thing the probe watches, and what counts as an answer from it."""

    name: str
    path: str
    tolerate: int
    # When set, the body must contain this substring for the sample to count.
    expect_body: str | None = None
    # False for targets that only prove reachability, so output cannot be
    # misread as a statement about the application's health.
    is_health_signal: bool = True


@dataclass
class Sample:
    """One request. ``status`` is None when no HTTP response was obtained."""

    status: int | None
    elapsed_s: float
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and 200 <= self.status < 400


@dataclass
class TargetResult:
    target: Target
    url: str
    samples: list[Sample] = field(default_factory=list)

    @property
    def ok_count(self) -> int:
        return sum(1 for s in self.samples if s.ok)

    @property
    def fail_count(self) -> int:
        return len(self.samples) - self.ok_count

    @property
    def down(self) -> bool:
        """More failures than this target tolerates."""
        return self.fail_count > self.target.tolerate

    @property
    def latencies(self) -> list[float]:
        return sorted(s.elapsed_s for s in self.samples if s.ok)

    @property
    def median_s(self) -> float | None:
        lat = self.latencies
        return statistics.median(lat) if lat else None

    @property
    def max_s(self) -> float | None:
        lat = self.latencies
        return lat[-1] if lat else None

    def first_error(self) -> str | None:
        return next((s.error for s in self.samples if s.error), None)


def check_base_url(url: str) -> str | None:
    """Return a complaint about ``url``, or None if it is usable.

    Operator error and an unmeasurable cluster must not look alike, so this is
    called from ``main`` before any sampling: a bad ``--base-url`` is a usage
    error (exit 3), not ``INCONCLUSIVE`` (exit 2). ``file:`` through urlopen
    would make a local file look like a healthy service, which is the one lie a
    probe must never tell.
    """
    if not url.startswith(("http://", "https://")):
        return f"--base-url must be http:// or https://, got {url!r}"
    return None


def probe_once(url: str, timeout_s: float, expect_body: str | None = None) -> Sample:
    """One request. Never raises: a probe that crashes cannot return a verdict."""
    started = time.monotonic()
    try:
        complaint = check_base_url(url)
        if complaint is not None:
            raise ValueError(complaint)
        headers = {"User-Agent": "sentinel-probe-check/1"}
        request = urllib.request.Request(url, headers=headers)  # noqa: S310
        with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310
            body = response.read(MAX_BODY_BYTES)
            elapsed = time.monotonic() - started
            if expect_body is not None and expect_body.encode() not in body:
                return Sample(
                    status=response.status,
                    elapsed_s=elapsed,
                    error=(
                        f"body did not contain {expect_body!r} -- this path is "
                        f"answering, but not from the expected backend"
                    ),
                )
            return Sample(status=response.status, elapsed_s=elapsed)
    except urllib.error.HTTPError as exc:
        # An HTTP error is still an answer: the path works, the app said no.
        return Sample(
            status=exc.code, elapsed_s=time.monotonic() - started, error=f"HTTP {exc.code}"
        )
    except Exception as exc:  # noqa: BLE001 - a timeout or refusal is data, not a bug
        return Sample(
            status=None,
            elapsed_s=time.monotonic() - started,
            error=f"{type(exc).__name__}: {exc}",
        )


def measure(
    base_url: str,
    targets: list[Target],
    samples: int,
    timeout_s: float,
    interval_s: float,
) -> dict[str, TargetResult]:
    """Sample every target round-robin so their readings are contemporaneous.

    Sampling each target to completion in turn would let a slow target be graded
    against evidence from minutes earlier; see the module docstring.
    """
    base = base_url.rstrip("/")
    results = {t.name: TargetResult(target=t, url=base + t.path) for t in targets}
    for round_index in range(samples):
        for target in targets:
            result = results[target.name]
            result.samples.append(probe_once(result.url, timeout_s, target.expect_body))
        if round_index < samples - 1:
            time.sleep(interval_s)
    return results


def decide(canary: TargetResult, store: TargetResult) -> tuple[Verdict, str]:
    """Canary first. If we cannot trust the instrument, we do not grade the system.

    Order is not stylistic. Grading the store first would report every
    broken-path run as ``FAILED`` -- "a real fault that was not recovered" --
    manufacturing confident negative readings out of blindness. Checking the
    canary first makes blindness strictly dominant, so the only way to reach
    ``FAILED`` is positive evidence the instrument worked plus negative evidence
    about the subject. An honest ``INCONCLUSIVE`` costs one lost trial; a wrong
    ``FAILED`` corrupts the metric.
    """
    n = len(canary.samples)
    if canary.down:
        return (
            Verdict.INCONCLUSIVE,
            f"the self-check canary failed {canary.fail_count}/{n} samples "
            f"(tolerating {canary.target.tolerate}), so the probe path itself is "
            f"unusable and no statement about the store is trustworthy. "
            f"First error: {canary.first_error()}",
        )
    if store.down:
        return (
            Verdict.FAILED,
            f"the canary answered {canary.ok_count}/{n} but the store failed "
            f"{store.fail_count}/{len(store.samples)} samples (tolerating "
            f"{store.target.tolerate}). The probe path is healthy, so this is the "
            f"system under test. First error: {store.first_error()}",
        )
    return (
        Verdict.SUCCESSFUL,
        f"canary {canary.ok_count}/{n}, store {store.ok_count}/{len(store.samples)}, "
        f"each within its own tolerance.",
    )


def _fmt(value: float | None) -> str:
    return "     -" if value is None else f"{value:6.3f}"


def build_targets(tolerate: int, tolerate_canary: int) -> list[Target]:
    return [
        Target(
            name="canary",
            path=CANARY_PATH,
            tolerate=tolerate_canary,
            expect_body=CANARY_BODY_MUST_CONTAIN,
        ),
        Target(
            name="store",
            path=STORE_PATH,
            tolerate=tolerate,
            # "/" is the frontend root. It proves the route reaches the app; it
            # says nothing about the checkout path the oracle will score. Do not
            # let a green here be read as "the demo is healthy" -- it has already
            # been SUCCESSFUL here while /api/products was at 100% failure.
            is_health_signal=False,
        ),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    parser.add_argument(
        "--tolerate",
        type=int,
        default=DEFAULT_TOLERATE,
        help="failed store samples allowed before it counts as down (D-026)",
    )
    parser.add_argument(
        "--tolerate-canary",
        type=int,
        default=DEFAULT_TOLERATE_CANARY,
        help="failed canary samples allowed; stricter than the store on purpose",
    )
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL_S)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    complaint = check_base_url(args.base_url)
    if complaint is not None:
        print(complaint, file=sys.stderr)
        return EXIT_USAGE
    if args.samples < 1:
        print("--samples must be at least 1", file=sys.stderr)
        return EXIT_USAGE
    for name, value in (("--tolerate", args.tolerate), ("--tolerate-canary", args.tolerate_canary)):
        if value < 0 or value >= args.samples:
            print(f"{name} must be >= 0 and < --samples", file=sys.stderr)
            return EXIT_USAGE

    targets = build_targets(args.tolerate, args.tolerate_canary)
    results = measure(args.base_url, targets, args.samples, args.timeout, args.interval)
    canary, store = results["canary"], results["store"]
    verdict, why = decide(canary, store)

    if args.json:
        print(
            json.dumps(
                {
                    "schema": 1,
                    "verdict": verdict.value,
                    "why": why,
                    "targets": {
                        name: {
                            "url": r.url,
                            "ok": r.ok_count,
                            "failed": r.fail_count,
                            "tolerate": r.target.tolerate,
                            "is_health_signal": r.target.is_health_signal,
                            "median_s": r.median_s,
                            "max_s": r.max_s,
                            "first_error": r.first_error(),
                        }
                        for name, r in results.items()
                    },
                },
                indent=2,
            )
        )
    else:
        print(f"probe route check  ({args.samples} samples/target, interleaved)")
        print(f"  {'target':8} {'ok':>5} {'fail':>5} {'tol':>4} {'median':>7} {'max':>7}  url")
        for name, r in results.items():
            print(
                f"  {name:8} {r.ok_count:5d} {r.fail_count:5d} {r.target.tolerate:4d} "
                f"{_fmt(r.median_s)} {_fmt(r.max_s)}  {r.url}"
            )
        print(f"\n  verdict: {verdict.value}")
        print(f"  because: {why}")
        print(
            "\n  note: 'store' is the frontend root -- a reachability check, not a "
            "statement\n        about the checkout path the oracle will score."
        )

    return verdict.exit_code


if __name__ == "__main__":
    sys.exit(main())
