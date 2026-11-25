#!/usr/bin/env python3
"""The quiet-baseline gate: with nothing injected, does the rig stay quiet?

`docs/PLAN.md` M1 requires this before any threshold is set or any recovery
deadline is measured, and `BUILD_LOG.md` is explicit: do not set the SLO
thresholds against an install that has not been shown to be quiet. A single
green `probe_check` run does not show that. It shows one moment.

What it watches, and why each one is here rather than being assumed:

  verdict        the oracle must return SUCCESSFUL on EVERY tick. One
                 INCONCLUSIVE in a quiet baseline means the instrument is
                 flaky, and a flaky instrument biases both arms toward
                 "not recovered" (D-028).
  /api/products  because `store` is the frontend root, a reachability check.
                 It has read 12/12 in the same minute /api/products was 0/12
                 (BUILD_LOG 2026-11-23). Green there is not health.
  flagd cpu      against the 500m limit added in D-029.
  opensearch RSS it OOMKilled 5 times against the old 1100Mi limit. The point
                 is the TREND, not the instant: a slow climb means the raise
                 postponed the kill rather than preventing it.
  restarts       an unprompted restart mid-trial is, on the no-op arm,
                 indistinguishable from the injected fault doing something.
  binding        the LB must stay on loopback. It silently bound 0.0.0.0 once.

Exit 0 only if every tick returned SUCCESSFUL. Anything else is exit 1: this is
a gate, not a report.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Final

CONTEXT: Final = "k3d-sentinel"
NAMESPACE: Final = "otel-demo"
LB_CONTAINER: Final = "k3d-sentinel-serverlb"
API_URL: Final = "http://127.0.0.1:18080/api/products"
LOOPBACK_BIND: Final = "127.0.0.1:18080"
NEW_OPENSEARCH_LIMIT_MI: Final = 2048
OLD_OPENSEARCH_LIMIT_MI: Final = 1100

EXIT_OK: Final = 0
EXIT_GATE_FAILED: Final = 1
EXIT_USAGE: Final = 3


@dataclass
class Tick:
    tick: int
    utc: str
    verdict: str
    probe_exit: int
    api_status: str
    node_cpu: str
    flagd_cpu: str
    flagd_mem: str
    opensearch_mem: str
    opensearch_restarts: str
    namespace_restarts: int
    binding: str


def _run(argv: list[str], timeout: float = 120.0) -> tuple[int, str]:
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell, caller resolves the path
            argv, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return -1, ""
    return done.returncode, done.stdout.strip()


def _http_status(url: str) -> str:
    try:
        with urllib.request.urlopen(url, timeout=15) as response:  # noqa: S310 - literal loopback
            return str(response.status)
    except urllib.error.HTTPError as exc:
        return str(exc.code)
    except Exception as exc:  # a probe must never raise: any failure is data, not a crash
        return type(exc).__name__


def _mi(value: str) -> int | None:
    match = re.fullmatch(r"(\d+)Mi", value)
    return int(match.group(1)) if match else None


class Cluster:
    """Every read names its context explicitly.

    Starting Docker Desktop silently repoints kubectl's current context, which is
    how the demo once got installed onto the wrong cluster.
    """

    def __init__(self, kubectl: str, docker: str) -> None:
        self.kubectl = kubectl
        self.docker = docker

    def _k(self, *args: str) -> tuple[int, str]:
        return _run([self.kubectl, "--context", CONTEXT, *args])

    def _kn(self, *args: str) -> tuple[int, str]:
        return _run([self.kubectl, "--context", CONTEXT, "-n", NAMESPACE, *args])

    def top_pod(self, selector: str) -> tuple[str, str]:
        rc, out = self._kn("top", "pod", "--no-headers", "-l", selector)
        if rc != 0 or not out:
            return "?", "?"
        fields = out.splitlines()[0].split()
        return (fields[1], fields[2]) if len(fields) >= 3 else ("?", "?")

    def node_cpu(self) -> str:
        rc, out = self._k("top", "node", "--no-headers")
        if rc != 0 or not out:
            return "?"
        fields = out.splitlines()[0].split()
        return fields[1] if len(fields) >= 2 else "?"

    def namespace_restarts(self) -> int:
        rc, out = self._kn(
            "get",
            "pods",
            "-o",
            "jsonpath={range .items[*]}{.status.containerStatuses[*].restartCount} {end}",
        )
        if rc != 0 or not out:
            return -1
        return sum(int(token) for token in out.split() if token.isdigit())

    def opensearch_restarts(self) -> str:
        rc, out = self._kn(
            "get",
            "pod",
            "opensearch-0",
            "-o",
            "jsonpath={.status.containerStatuses[0].restartCount}",
        )
        return out if rc == 0 and out else "?"

    def lb_binding(self) -> str:
        rc, out = _run([self.docker, "port", LB_CONTAINER, "80/tcp"])
        return ",".join(out.split()) if rc == 0 and out else "?"


def one_tick(cluster: Cluster, index: int) -> Tick:
    rc, out = _run([sys.executable, "chaos/probe_check.py"], timeout=300)
    match = re.search(r"verdict:\s*(\w+)", out)
    flagd_cpu, flagd_mem = cluster.top_pod("opentelemetry.io/name=flagd")
    return Tick(
        tick=index,
        utc=datetime.now(UTC).strftime("%H:%M:%S"),
        verdict=match.group(1) if match else "PARSE_FAIL",
        probe_exit=rc,
        api_status=_http_status(API_URL),
        node_cpu=cluster.node_cpu(),
        flagd_cpu=flagd_cpu,
        flagd_mem=flagd_mem,
        opensearch_mem=cluster.top_pod("app.kubernetes.io/name=opensearch")[1],
        opensearch_restarts=cluster.opensearch_restarts(),
        namespace_restarts=cluster.namespace_restarts(),
        binding=cluster.lb_binding(),
    )


def _report_opensearch_trend(ticks: list[Tick]) -> None:
    """The trend is the whole point of watching opensearch.

    A flat series means the limit raise fixed it; a climbing one means the raise
    only bought time, and calling that "fixed" off a short soak would be exactly
    the overclaim this file exists to prevent.
    """
    mem = [value for tick in ticks if (value := _mi(tick.opensearch_mem)) is not None]
    if len(mem) < 4:
        return
    tail = mem[len(mem) // 3 :]  # drop startup transients
    per_tick = (tail[-1] - tail[0]) / max(1, len(tail) - 1)
    print(
        f"\n  opensearch RSS: {mem[0]}Mi -> {mem[-1]}Mi (max {max(mem)}Mi), "
        f"delta {mem[-1] - mem[0]:+d}Mi over {len(ticks)} ticks"
    )
    if max(mem) > OLD_OPENSEARCH_LIMIT_MI:
        print(
            f"    NOTE: above the OLD {OLD_OPENSEARCH_LIMIT_MI}Mi limit, so raising to "
            f"{NEW_OPENSEARCH_LIMIT_MI}Mi was necessary, not precautionary."
        )
    headroom = NEW_OPENSEARCH_LIMIT_MI - mem[-1]
    if per_tick > 0.05:
        print(f"    trend {per_tick:+.2f} Mi/tick; {headroom}Mi of headroom left.")
        print("    NOT FIXED, POSTPONED: a long scored run must watch this.")
    else:
        print(f"    trend flat ({per_tick:+.2f} Mi/tick); {headroom}Mi headroom.")


def summarise(ticks: list[Tick]) -> bool:
    print("\n===== SOAK SUMMARY =====")
    print(f"ticks: {len(ticks)}")
    for label, values in (
        ("verdicts", [t.verdict for t in ticks]),
        ("/api/products", [t.api_status for t in ticks]),
        ("bindings", [t.binding for t in ticks]),
        ("opensearch restarts", [t.opensearch_restarts for t in ticks]),
        ("namespace restarts", [str(t.namespace_restarts) for t in ticks]),
        ("flagd cpu", [t.flagd_cpu for t in ticks]),
    ):
        counts = Counter(values)
        print(f"  {label:22} " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))

    node = [int(m.group(1)) for t in ticks if (m := re.fullmatch(r"(\d+)m", t.node_cpu))]
    if node:
        print(
            f"  {'node cpu':22} min={min(node)}m "
            f"median={int(statistics.median(node))}m max={max(node)}m"
        )

    _report_opensearch_trend(ticks)

    bad_bind = {t.binding for t in ticks} - {LOOPBACK_BIND}
    if bad_bind:
        print(f"\n  !! the LB left loopback during the soak: {sorted(bad_bind)}")

    passed = all(t.verdict == "SUCCESSFUL" for t in ticks) and not bad_bind
    good = sum(1 for t in ticks if t.verdict == "SUCCESSFUL")
    print(f"\nQUIET-BASELINE GATE: {'PASS' if passed else 'FAIL'} ({good}/{len(ticks)} SUCCESSFUL)")
    return passed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Quiet-baseline soak for the M1 rig.")
    parser.add_argument("--ticks", type=int, default=35)
    parser.add_argument("--interval", type=float, default=60.0)
    parser.add_argument("--out", default="", help="write per-tick rows as JSON here")
    args = parser.parse_args(argv)
    if args.ticks < 1 or args.interval < 0:
        print("--ticks must be >= 1 and --interval >= 0", file=sys.stderr)
        return EXIT_USAGE

    kubectl, docker = shutil.which("kubectl"), shutil.which("docker")
    if kubectl is None or docker is None:
        print("kubectl and docker must both be on PATH", file=sys.stderr)
        return EXIT_USAGE
    cluster = Cluster(kubectl, docker)

    print(
        f"soak: {args.ticks} ticks x {args.interval:g}s "
        f"(~{args.ticks * args.interval / 60:.0f} min), "
        f"started {datetime.now(UTC):%H:%M:%SZ}",
        flush=True,
    )
    print(
        f"{'tick':>4} {'utc':>9} {'verdict':>12} {'/api':>5} {'node':>7} "
        f"{'flagd':>6} {'os_mem':>8} {'os_rs':>5} {'ns_rs':>5} {'bind':>16}",
        flush=True,
    )

    ticks: list[Tick] = []
    for index in range(1, args.ticks + 1):
        tick = one_tick(cluster, index)
        ticks.append(tick)
        print(
            f"{tick.tick:>4} {tick.utc:>9} {tick.verdict:>12} {tick.api_status:>5} "
            f"{tick.node_cpu:>7} {tick.flagd_cpu:>6} {tick.opensearch_mem:>8} "
            f"{tick.opensearch_restarts:>5} {tick.namespace_restarts:>5} {tick.binding:>16}",
            flush=True,
        )
        if args.out:
            with open(args.out, "w", encoding="utf-8") as handle:
                json.dump([asdict(t) for t in ticks], handle, indent=1)
        if index < args.ticks:
            time.sleep(args.interval)

    return EXIT_OK if summarise(ticks) else EXIT_GATE_FAILED


if __name__ == "__main__":
    sys.exit(main())
