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
network and host kernel with the cluster.

The verdict is three-valued (D-026), borrowed from Argo Rollouts because it is
the mature precedent for this loop:

* ``SUCCESSFUL``   -- the store answered within tolerance.
* ``FAILED``       -- the store did not, *and the canary did*, so the fault is real.
* ``INCONCLUSIVE`` -- the canary did not answer either, so we cannot measure.

The canary is what makes the distinction possible. On the no-op arm "the service
is broken" and "my probe path is broken" are the same observation from outside,
and that arm is exactly where a lost reading corrupts
``attributable = recovery(agent) - recovery(no-op)``. ``INCONCLUSIVE`` is never
recovery: the oracle degrades closed (PLAN 11.4).

A verdict is several samples, never one, also per D-026: one failed scrape must
not decide a trial. The sample count and tolerated-failure count here are
**defaults for a route check, not the measured per-class deadlines** M1 owes.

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

# Route-check defaults. The scored oracle's values are measured per fault class
# (D-023/D-026) and do not come from here.
DEFAULT_SAMPLES: Final = 12
DEFAULT_TOLERATE: Final = 1
DEFAULT_TIMEOUT_S: Final = 10.0
DEFAULT_INTERVAL_S: Final = 0.25


class Verdict(Enum):
    """Three-valued, per D-026. The names match Argo Rollouts' phases."""

    SUCCESSFUL = "SUCCESSFUL"
    FAILED = "FAILED"
    INCONCLUSIVE = "INCONCLUSIVE"

    @property
    def exit_code(self) -> int:
        return {"SUCCESSFUL": 0, "FAILED": 1, "INCONCLUSIVE": 2}[self.value]


@dataclass
class Sample:
    """One request. ``status`` is None when no HTTP response was obtained."""

    status: int | None
    elapsed_s: float
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status is not None and 200 <= self.status < 400


@dataclass
class TargetResult:
    url: str
    samples: list[Sample] = field(default_factory=list)

    @property
    def ok_count(self) -> int:
        return sum(1 for s in self.samples if s.ok)

    @property
    def fail_count(self) -> int:
        return len(self.samples) - self.ok_count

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


def probe_once(url: str, timeout_s: float) -> Sample:
    """One request. Never raises: a probe that crashes cannot return a verdict."""
    started = time.monotonic()
    try:
        # --base-url is operator input, so the scheme is checked rather than assumed.
        # `file:` through urlopen would make a local file look like a healthy service,
        # which is the one lie a probe must never tell.
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"refusing non-HTTP URL: {url!r}")
        headers = {"User-Agent": "sentinel-probe-check/1"}
        request = urllib.request.Request(url, headers=headers)  # noqa: S310
        with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310
            response.read()
            return Sample(status=response.status, elapsed_s=time.monotonic() - started)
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


def measure(url: str, samples: int, timeout_s: float, interval_s: float) -> TargetResult:
    result = TargetResult(url=url)
    for i in range(samples):
        result.samples.append(probe_once(url, timeout_s))
        if i < samples - 1:
            time.sleep(interval_s)
    return result


def decide(canary: TargetResult, store: TargetResult, tolerate: int) -> tuple[Verdict, str]:
    """Canary first. If we cannot trust the instrument, we do not grade the system."""
    if canary.fail_count > tolerate:
        return (
            Verdict.INCONCLUSIVE,
            f"the self-check canary failed {canary.fail_count}/{len(canary.samples)} "
            f"samples (tolerating {tolerate}), so the probe path itself is unusable and "
            f"no statement about the store is trustworthy. First error: "
            f"{canary.first_error()}",
        )
    if store.fail_count > tolerate:
        return (
            Verdict.FAILED,
            f"the canary answered {canary.ok_count}/{len(canary.samples)} but the store "
            f"failed {store.fail_count}/{len(store.samples)} samples (tolerating "
            f"{tolerate}). The probe path is healthy, so this is the system under test. "
            f"First error: {store.first_error()}",
        )
    return (
        Verdict.SUCCESSFUL,
        f"canary {canary.ok_count}/{len(canary.samples)}, "
        f"store {store.ok_count}/{len(store.samples)}, within tolerance {tolerate}.",
    )


def _fmt(value: float | None) -> str:
    return "     -" if value is None else f"{value:6.3f}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    parser.add_argument(
        "--tolerate",
        type=int,
        default=DEFAULT_TOLERATE,
        help="failed samples allowed per target before it counts as down (D-026)",
    )
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL_S)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    if args.samples < 1:
        print("--samples must be at least 1", file=sys.stderr)
        return 3
    if args.tolerate < 0 or args.tolerate >= args.samples:
        print("--tolerate must be >= 0 and < --samples", file=sys.stderr)
        return 3

    base = args.base_url.rstrip("/")
    canary = measure(base + CANARY_PATH, args.samples, args.timeout, args.interval)
    store = measure(base + STORE_PATH, args.samples, args.timeout, args.interval)
    verdict, why = decide(canary, store, args.tolerate)

    if args.json:
        print(
            json.dumps(
                {
                    "verdict": verdict.value,
                    "why": why,
                    "tolerate": args.tolerate,
                    "targets": {
                        name: {
                            "url": r.url,
                            "ok": r.ok_count,
                            "failed": r.fail_count,
                            "median_s": r.median_s,
                            "max_s": r.max_s,
                            "first_error": r.first_error(),
                        }
                        for name, r in (("canary", canary), ("store", store))
                    },
                },
                indent=2,
            )
        )
    else:
        print(f"probe route check  ({args.samples} samples/target, tolerating {args.tolerate})")
        print(f"  {'target':8} {'ok':>5} {'fail':>5} {'median':>7} {'max':>7}  url")
        for name, r in (("canary", canary), ("store", store)):
            print(
                f"  {name:8} {r.ok_count:5d} {r.fail_count:5d} "
                f"{_fmt(r.median_s)} {_fmt(r.max_s)}  {r.url}"
            )
        print(f"\n  verdict: {verdict.value}")
        print(f"  because: {why}")

    return verdict.exit_code


if __name__ == "__main__":
    sys.exit(main())
