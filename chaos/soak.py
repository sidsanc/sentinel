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
  flag state     nothing may be injected. Flag state IS the fault ground truth
                 (D-030), and this file's first line promises "nothing
                 injected" -- which it did not check until SEN-3. A soak against
                 a cluster with a live `adFailure` flag WOULD HAVE PASSED,
                 because none of the six signals above touch the ad path. Said
                 as a counterfactual, not as history: no such soak was ever run.
                 The inference is from the code -- the old predicate had no flag
                 term at all, and an injection predating the soak leaves both
                 restart counters flat.

Exit 0 only if every tick returned SUCCESSFUL. Anything else is exit 1: this is
a gate, not a report.

All SEVEN gate (SEN-1 widened the first six; SEN-3 added flag state). Each one
can fail the run on its own, and every gating condition below was break-verified
against a named test -- neutralised one at a time, the named test watched to go
red, this file restored and confirmed byte-identical. D-032 lists SEN-1's eleven;
D-034 lists SEN-3's, in this file and in flags.py. Three deliberate limits:

  * opensearch RSS gates on HEADROOM (max reading under 90% of the limit), not
    on the slope. The slope's `Mi/tick` divides by surviving readings rather
    than elapsed ticks, so gating on it would gate on a wrong number. SEN-6
    fixes that arithmetic and then adds the slope to this gate.

    Be concrete about what that leaves open, because it is the signal's whole
    stated point: a monotone 400 -> 1800Mi climb, 88% of the limit, PASSES this
    gate today. Only the ceiling is enforced, not the trajectory toward it.
  * flagd's CPU ceiling is the 500m constant from D-029, not the live limit.
    Reading it live needs a cluster, and this predicate is pure so it can be
    tested without one. SEN-2 owns closing that duplication.
  * flag state is read ONCE, at tick 0, not every tick. So "nothing is injected
    at the start" is what this gate certifies, not "nothing was injected
    during". A mid-soak flip is not directly watched -- though D-030 requires a
    flagd RESTART to propagate one, and the restart signals do gate on that.
    Per-tick reads would each stand up a port-forward; the injector that would
    flip anything is not written yet.

A reading that cannot be read FAILS the gate for the signal it belongs to. An
unreadable signal is not a quiet one; see D-031. `node_cpu` and `flagd_mem` are
the exceptions, because they are host context rather than rig health.
`node_cpu` is printed in the summary; `flagd_mem` is only written to `--out`
and is printed nowhere, so it is RECORDED rather than reported (SEN-7).

## Readings that cannot be read say so

Every reader here returns a marker rather than a plausible-looking number when
it cannot get a trustworthy one:

  MISSING    "?"       kubectl failed, or returned nothing
  AMBIGUOUS  "?multi"  more than one pod/node matched, so no single reading

`AMBIGUOUS` exists because `splitlines()[0]` silently read whichever row
kubectl happened to list first. BUILD_LOG 2026-11-24 records the identical bug
one file over, where `.items[0]` during a rollout read whichever pod sorted
first.

Scope of that risk, stated precisely rather than inflated: THIS script is the
quiet-baseline soak, so nothing is injected while it runs and flagd is not
expected to be mid-rollout. Two matching flagd pods is the normal state during
*injection* (D-030 restarts flagd to flip a flag), and the injector is not
written yet. So here the marker guards against an out-of-band restart, a chart
bump, or a node count above one -- and against the future injector, which will
read these same helpers.
"""

from __future__ import annotations

import argparse
import json
import pathlib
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
from typing import Any, Final

CONTEXT: Final = "k3d-sentinel"
NAMESPACE: Final = "otel-demo"
LB_CONTAINER: Final = "k3d-sentinel-serverlb"
API_URL: Final = "http://127.0.0.1:18080/api/products"
LOOPBACK_BIND: Final = "127.0.0.1:18080"
NEW_OPENSEARCH_LIMIT_MI: Final = 2048
OLD_OPENSEARCH_LIMIT_MI: Final = 1100

# D-029 gave flagd a 500m CPU limit. Hardcoded rather than read from the live
# pod, because this gate is a pure predicate and must stay testable without a
# cluster. SEN-2 owns removing the duplication by reading the running object.
FLAGD_CPU_LIMIT_M: Final = 500

# opensearch must keep HEADROOM under its limit, not merely sit below it: a
# reading at 99% is a pod about to die, and D-029 raised this limit precisely
# because it OOMKilled five times against the old one.
OPENSEARCH_GATE_FRACTION: Final = 0.9

SUCCESSFUL: Final = "SUCCESSFUL"
API_OK: Final = "200"

MISSING: Final = "?"
AMBIGUOUS: Final = "?multi"

# Fewer usable memory readings than this and a trend line is noise, not signal.
MIN_TREND_READINGS: Final = 4

EXIT_OK: Final = 0
EXIT_GATE_FAILED: Final = 1
EXIT_USAGE: Final = 3

BYTES_PER_MI: Final = 1048576.0

# A Kubernetes quantity accepts binary suffixes, decimal suffixes, or none at
# all (meaning bytes). `kubectl top` prints Mi today; that is a formatting
# choice, not a guarantee, and the old `^\d+Mi$` match dropped anything else
# out of the trend without a word.
_BINARY_SUFFIX_TO_MI: Final[dict[str, float]] = {
    "Ki": 1.0 / 1024.0,
    "Mi": 1.0,
    "Gi": 1024.0,
    "Ti": 1024.0 * 1024.0,
}
_DECIMAL_SUFFIX_TO_MI: Final[dict[str, float]] = {
    "k": 1000.0 / BYTES_PER_MI,
    "K": 1000.0 / BYTES_PER_MI,
    "M": 1000.0**2 / BYTES_PER_MI,
    "G": 1000.0**3 / BYTES_PER_MI,
    "T": 1000.0**4 / BYTES_PER_MI,
}
_QUANTITY_RE: Final = re.compile(r"^([0-9]+(?:\.[0-9]+)?)([A-Za-z]*)$")
_CPU_RE: Final = re.compile(r"([0-9]+(?:\.[0-9]+)?)(m?)")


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
    """A Kubernetes memory quantity in MiB, or None if it cannot be read.

    Accepts binary suffixes (Ki/Mi/Gi/Ti), decimal ones (k/K/M/G/T) and a bare
    number, which Kubernetes defines as bytes. Returns None for markers like
    "?" and for anything unparseable -- but callers must report that count
    rather than drop it, because silence about opensearch reads as "nothing to
    report" about the one component that OOMKilled five times.
    """
    match = _QUANTITY_RE.match(value.strip())
    if match is None:
        return None
    number, suffix = match.group(1), match.group(2)
    try:
        magnitude = float(number)
    except ValueError:  # pragma: no cover - the regex already constrains this
        return None
    if not suffix:
        return int(magnitude / BYTES_PER_MI)
    if suffix in _BINARY_SUFFIX_TO_MI:
        return int(magnitude * _BINARY_SUFFIX_TO_MI[suffix])
    if suffix in _DECIMAL_SUFFIX_TO_MI:
        return int(magnitude * _DECIMAL_SUFFIX_TO_MI[suffix])
    return None


def _single_row(output: str) -> list[str] | None:
    """The fields of the one and only row in `output`, or None.

    None means "no trustworthy single reading": either nothing came back, or
    several rows did. Returning the first of several is how a rollout gets
    graded against whichever pod kubectl listed first.
    """
    rows = [line for line in output.splitlines() if line.strip()]
    if len(rows) != 1:
        return None
    return rows[0].split()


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
        """(cpu, memory) for the single pod matching `selector`.

        AMBIGUOUS when more than one pod matches, which is the normal state of
        a Deployment mid-rollout. A reading attributed to the wrong pod is
        worse than no reading, because it looks like data.
        """
        rc, out = self._kn("top", "pod", "--no-headers", "-l", selector)
        if rc != 0 or not out:
            return MISSING, MISSING
        fields = _single_row(out)
        if fields is None:
            return AMBIGUOUS, AMBIGUOUS
        return (fields[1], fields[2]) if len(fields) >= 3 else (MISSING, MISSING)

    def node_cpu(self) -> str:
        """CPU for the single node, or a marker.

        Same defect as top_pod had: k3d can run agents, and `--agents 1` would
        have made this read one arbitrary node's CPU as though it were the
        cluster's.
        """
        rc, out = self._k("top", "node", "--no-headers")
        if rc != 0 or not out:
            return MISSING
        fields = _single_row(out)
        if fields is None:
            return AMBIGUOUS
        return fields[1] if len(fields) >= 2 else MISSING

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
        return out if rc == 0 and out else MISSING

    def lb_binding(self) -> str:
        rc, out = _run([self.docker, "port", LB_CONTAINER, "80/tcp"])
        return ",".join(out.split()) if rc == 0 and out else MISSING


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

    Unreadable readings are counted out loud. The previous version returned
    without printing anything when fewer than four parsed, so an entire soak in
    which the selector matched nothing looked identical to one in which
    opensearch was perfectly flat.
    """
    readings = [_mi(tick.opensearch_mem) for tick in ticks]
    mem = [value for value in readings if value is not None]
    unreadable = len(readings) - len(mem)

    print(f"\n  opensearch RSS: {len(mem)}/{len(ticks)} readings parsed")

    if unreadable:
        raw = sorted({t.opensearch_mem for t in ticks if _mi(t.opensearch_mem) is None})
        print(f"    !! {unreadable} reading(s) unreadable, values: {raw}")

    if not mem:
        print("    !! NO usable opensearch memory reading in the entire soak.")
        print("       The `app.kubernetes.io/name=opensearch` selector may no longer")
        print("       match, or the pod was AMBIGUOUS throughout. This says NOTHING")
        print(f"       about the component that OOMKilled 5x against {OLD_OPENSEARCH_LIMIT_MI}Mi.")
        return

    if len(mem) < MIN_TREND_READINGS:
        print(
            f"    only {len(mem)} usable reading(s); fewer than {MIN_TREND_READINGS}, "
            "so no trend is claimed."
        )
        return

    tail = mem[len(mem) // 3 :]  # drop startup transients
    per_tick = (tail[-1] - tail[0]) / max(1, len(tail) - 1)
    print(
        f"    {mem[0]}Mi -> {mem[-1]}Mi (max {max(mem)}Mi), "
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


def _cpu_m(value: str) -> int | None:
    """Millicores from a `kubectl top` CPU reading, or None if unreadable.

    `kubectl top` prints millicores (`487m`) today, which is the only producer
    feeding this function right now. A bare number means whole cores and is
    scaled: misreading `2` as 2m would turn a pinned CPU into the quietest
    reading in the soak.

    Decimals are accepted because `0.5` and `1.5` are ordinary Kubernetes CPU
    quantities and SEN-2 will feed the LIVE limit through here. Rejecting them
    would not mean "ignored": `evaluate_gate` turns None into a gate FAILURE for
    flagd cpu, so a perfectly readable `cpu: 0.5` limit would have failed the
    gate as unreadable.
    """
    match = _CPU_RE.fullmatch(value.strip())
    if match is None:
        return None
    amount = float(match.group(1))
    return round(amount) if match.group(2) == "m" else round(amount * 1000)


@dataclass(frozen=True)
class FlagState:
    """What flagd said about the fault ground truth, or why it could not be read.

    Flag state IS the fault ground truth (D-030), and this file's first docstring
    line promises "with nothing injected". Until SEN-3 it never looked: a soak
    against a cluster with a live `adFailure` flag WOULD HAVE PASSED, because the
    probe hits `/` and the canary path, not the ad path. Nothing in the six
    watched signals would have moved. Counterfactual, not history -- see the
    module docstring.

    `error` set means flag state could not be read at all. That FAILS the gate --
    an unreadable ground truth is not a quiet one, which is D-031's rule applied
    to the one signal that was exempt from it.
    """

    total: int
    active: tuple[str, ...]
    expected_floor: int
    error: str | None = None

    @classmethod
    def unreadable(cls, reason: str) -> FlagState:
        return cls(total=0, active=(), expected_floor=0, error=reason)

    @classmethod
    def from_json(cls, text: str) -> FlagState:
        """Parse `chaos/flags.py --json`. Anything unexpected is unreadable, not quiet.

        Checked the way `flags.read_flags` checks OFREP, and for the same reason:
        a reader that trusts the envelope's shape turns "I did not understand the
        answer" into "the answer was empty", and empty reads here as quiet.
        """
        try:
            payload: Any = json.loads(text)
        except json.JSONDecodeError as exc:
            return cls.unreadable(f"flag state was not JSON: {exc}")
        if not isinstance(payload, dict):
            return cls.unreadable(f"flag state was {type(payload).__name__}, expected an object")
        missing = sorted({"total", "active", "expected_floor"} - set(payload))
        if missing:
            return cls.unreadable(f"flag state is missing {missing}")
        total, active, floor = payload["total"], payload["active"], payload["expected_floor"]
        if not isinstance(total, int) or isinstance(total, bool):
            return cls.unreadable(f"'total' was {type(total).__name__}, expected an int")
        if not isinstance(floor, int) or isinstance(floor, bool):
            return cls.unreadable(f"'expected_floor' was {type(floor).__name__}, expected an int")
        # A floor of 0 or less cannot gate anything: `total < floor` is then false
        # for every total, including zero. That turns "flagd returned nothing"
        # into a PASS -- the state flags.py calls the most dangerous output it can
        # produce, reachable through the envelope rather than through flagd. The
        # type check above is not enough; trusting the envelope's VALUES is the
        # same mistake as trusting its shape, one step in. Found by SEN-3's
        # explainer pass.
        if floor <= 0:
            return cls.unreadable(f"'expected_floor' was {floor}, which cannot gate anything")
        if total < 0:
            return cls.unreadable(f"'total' was {total}, and a negative flag count is not a count")
        if not isinstance(active, list) or any(not isinstance(k, str) for k in active):
            return cls.unreadable("'active' was not a list of flag names")
        return cls(total=total, active=tuple(active), expected_floor=floor)


def read_flag_state(python: str, script: str, *, timeout: float = 90.0) -> FlagState:
    """Run `chaos/flags.py --json` and read what it says. Not pure: spawns a process.

    Deliberately a subprocess rather than an import. `chaos/` is not a package
    (tests load each module by path), and `flags.py` owns the port-forward, the
    OFREP contract, the chart's flag floor and the active/off rule. Shelling out
    keeps exactly one copy of all four; importing by path would too, but every
    reader here already shells out to kubectl, so this is the shape the file
    already has.

    EMPTY stdout is where the exit code and the last stderr line are attached,
    because that is how flags.py reports a dead port-forward or a missing
    ConfigMap -- diagnostics go to stderr, so stdout is empty. Stdout that is
    non-empty but unparseable falls through to `from_json`, which reports the
    parse failure and drops the exit code; the verdict is still UNREADABLE, never
    quiet, but the diagnosis is thinner. Said precisely because the earlier
    wording here claimed the unparseable case carried the exit code, and it does
    not. Found by SEN-3's explainer pass.
    """
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell, caller resolves the path
            [python, script, "--json"], capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return FlagState.unreadable(f"flags.py did not answer within {timeout:g}s")
    except OSError as exc:
        return FlagState.unreadable(f"could not run flags.py: {exc}")

    if not done.stdout.strip():
        reason = done.stderr.strip().splitlines()
        return FlagState.unreadable(
            f"flags.py exited {done.returncode} and printed no flag state"
            + (f": {reason[-1]}" if reason else "")
        )
    return FlagState.from_json(done.stdout)


@dataclass(frozen=True)
class GateFailure:
    """One named signal, and why it failed. The name is what tests assert on."""

    signal: str
    detail: str


@dataclass(frozen=True)
class GateVerdict:
    """The gate's decision plus every reason for it, not just the first."""

    passed: bool
    failures: tuple[GateFailure, ...]

    def signals(self) -> list[str]:
        return sorted({f.signal for f in self.failures})


def _restart_counts(raw: list[str]) -> tuple[list[int], list[str]]:
    """Split restart readings into usable counts and unreadable values.

    A negative number counts as unreadable: `namespace_restarts` signals its own
    failure with -1 rather than a marker (SEN-7), and -1 restarts is not a fact
    about the cluster.
    """
    good: list[int] = []
    bad: list[str] = []
    for value in raw:
        text = value.strip()
        if text.isdigit():
            good.append(int(text))
        else:
            bad.append(value)
    return good, sorted(set(bad))


def flag_failures(flags: FlagState) -> list[GateFailure]:
    """Everything wrong with flag state, as gate failures. Pure.

    Its own function because `main` needs the same verdict at tick 0, before any
    tick exists, in order to warn that the run cannot certify anything. Inlining
    it in `evaluate_gate` and re-deriving the condition in `main` would be two
    copies of "what counts as injected", which is exactly the duplication the
    `--json` envelope exists to avoid one file over.
    """
    if flags.error is not None:
        return [GateFailure("flags", f"flag state is unreadable: {flags.error}")]

    failures = []
    if flags.active:
        failures.append(
            GateFailure(
                "flags",
                f"{len(flags.active)} flag(s) are NOT off, so something IS injected: "
                f"{sorted(flags.active)}",
            )
        )
    if flags.total < flags.expected_floor:
        # Separate from `active`, and both can fire: a short list can also
        # contain a live flag. "Every flag I can see is off" is not the same
        # claim as "every flag is off" when fifteen of eighteen did not load.
        failures.append(
            GateFailure(
                "flags",
                f"flagd returned {flags.total} flags, below the chart's "
                f"{flags.expected_floor}: the missing ones are unknown, not off",
            )
        )
    return failures


def evaluate_gate(
    ticks: list[Tick],
    *,
    flags: FlagState,
    flagd_cpu_limit_m: int = FLAGD_CPU_LIMIT_M,
    opensearch_limit_mi: int = NEW_OPENSEARCH_LIMIT_MI,
    max_fraction_of_limit: float = OPENSEARCH_GATE_FRACTION,
) -> GateVerdict:
    """Judge a soak. Pure: no printing, no cluster, no clock.

    Separated from `summarise` so each signal can be failed on its own in a test.
    While the gate was `all(verdict) and not bad_bind`, four of the six watched
    signals could not be break-verified AGAINST THE GATE, because they did not
    participate in the verdict -- there was no failing verdict to produce. Two of
    those four did have report-level break-verifications in D-031's round B; the
    gap was the gate, not every test that touched them.

    `flags` has no default ON PURPOSE. A default would have to mean something,
    and every candidate meaning is wrong: "quiet" lets a forgotten call site
    certify a baseline it never checked, and "unreadable" makes a forgotten call
    site fail loudly but still lets the argument be dropped from `summarise`
    without mypy saying a word. Required, so `mypy --strict` names every caller
    that has not decided. This is the signal whose absence was the entire bug.
    """
    if not ticks:
        return GateVerdict(
            False,
            (GateFailure("ticks", "the soak produced no ticks at all"),),
        )

    failures: list[GateFailure] = []
    total = len(ticks)

    # 1. The oracle. One INCONCLUSIVE in a quiet baseline is a flaky instrument,
    #    and a flaky instrument biases BOTH arms toward "not recovered" (D-028).
    off_verdict = sorted({t.verdict for t in ticks} - {SUCCESSFUL})
    if off_verdict:
        count = sum(1 for t in ticks if t.verdict != SUCCESSFUL)
        failures.append(
            GateFailure("verdict", f"{count}/{total} ticks were not {SUCCESSFUL}: {off_verdict}")
        )

    # 2. The LB must stay on loopback. It silently bound 0.0.0.0 once.
    bad_bind = sorted({t.binding for t in ticks} - {LOOPBACK_BIND})
    if bad_bind:
        failures.append(GateFailure("binding", f"the LB left loopback: {bad_bind}"))

    # 3. /api/products. The docstring's own argument for collecting it is that
    #    `store` read 12/12 in the same minute this read 0/12, so the root being
    #    green is not health -- and then it graded only on the root.
    bad_api = sorted({t.api_status for t in ticks} - {API_OK})
    if bad_api:
        count = sum(1 for t in ticks if t.api_status != API_OK)
        failures.append(
            GateFailure("/api/products", f"{count}/{total} ticks were not {API_OK}: {bad_api}")
        )

    # 4. Restarts, as a CLIMB rather than an absolute count. The docstring says
    #    "an unprompted restart MID-TRIAL", which is a delta: a pod that already
    #    had five restarts before the soak began is history, not a quiet-baseline
    #    failure. A count that rises while nothing is injected is.
    for label, raw in (
        ("namespace restarts", [str(t.namespace_restarts) for t in ticks]),
        ("opensearch restarts", [t.opensearch_restarts for t in ticks]),
    ):
        counts, unreadable = _restart_counts(raw)
        if unreadable:
            failures.append(GateFailure(label, f"unreadable on some ticks: {unreadable}"))
        # Consecutive readings rather than min/max. Both detect the same bad
        # series, but min/max cannot say WHICH WAY the count moved: it reported a
        # counter falling 5 -> 0 as "climbed 0 -> 5", handing the operator an
        # inverted fact about its own cluster. A fall is still a failure -- a
        # restart counter only resets when the pod is replaced, and a pod being
        # replaced underneath the soak is not a quiet baseline either.
        steps = list(zip(counts, counts[1:], strict=False))
        rose = [(before, after) for before, after in steps if after > before]
        fell = [(before, after) for before, after in steps if after < before]
        if rose:
            failures.append(
                GateFailure(
                    label,
                    f"restarted mid-soak: the count rose {rose[0][0]} -> "
                    f"{max(after for _, after in rose)}",
                )
            )
        if fell:
            failures.append(
                GateFailure(
                    label,
                    f"the count FELL {fell[0][0]} -> {fell[0][1]}, so a pod was replaced mid-soak",
                )
            )

    # 5. flagd CPU against its limit. Nothing in this file compared them before.
    readings = [(t.flagd_cpu, _cpu_m(t.flagd_cpu)) for t in ticks]
    unreadable_cpu = sorted({raw for raw, milli in readings if milli is None})
    if unreadable_cpu:
        failures.append(GateFailure("flagd cpu", f"unreadable on some ticks: {unreadable_cpu}"))
    at_limit = [milli for _, milli in readings if milli is not None and milli >= flagd_cpu_limit_m]
    if at_limit:
        failures.append(
            GateFailure(
                "flagd cpu",
                f"{len(at_limit)}/{total} ticks reached its {flagd_cpu_limit_m}m "
                f"limit (worst {max(at_limit)}m)",
            )
        )

    # 6. opensearch RSS headroom. See the module docstring: this gates on the
    #    ceiling, not the slope, because the slope's denominator is wrong (SEN-6).
    ceiling = opensearch_limit_mi * max_fraction_of_limit
    memory = [(t.opensearch_mem, _mi(t.opensearch_mem)) for t in ticks]
    unreadable_mem = sorted({raw for raw, value in memory if value is None})
    if unreadable_mem:
        failures.append(
            GateFailure("opensearch RSS", f"unreadable on some ticks: {unreadable_mem}")
        )
    hot = [value for _, value in memory if value is not None and value >= ceiling]
    if hot:
        failures.append(
            GateFailure(
                "opensearch RSS",
                f"reached {max(hot)}Mi, at or past {max_fraction_of_limit:.0%} of the "
                f"{opensearch_limit_mi}Mi limit",
            )
        )

    # 7. Flag state: is anything actually injected? This file's FIRST docstring
    #    line is "with nothing injected, does the rig stay quiet?" and until
    #    SEN-3 nothing here read flag state at all. A soak against a cluster with
    #    a live `adFailure` flag would have passed, because none of the six
    #    signals above touch the ad path -- the probe hits `/` and the canary
    #    path. Counterfactual: no such soak was run.
    failures += flag_failures(flags)

    return GateVerdict(not failures, tuple(failures))


def summarise(ticks: list[Tick], flags: FlagState) -> bool:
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

    # Unreadable node readings are announced, not dropped. Before AMBIGUOUS
    # existed a multi-node cluster printed a wrong-but-present number here; if
    # this only filtered, the marker would make the whole line VANISH instead,
    # trading one silent failure for another. D-031 rule 3 applies to every
    # reader, not only to opensearch.
    node = [int(m.group(1)) for t in ticks if (m := re.fullmatch(r"(\d+)m", t.node_cpu))]
    unreadable_node = sorted({t.node_cpu for t in ticks if not re.fullmatch(r"(\d+)m", t.node_cpu)})
    if node:
        print(
            f"  {'node cpu':22} min={min(node)}m "
            f"median={int(statistics.median(node))}m max={max(node)}m "
            f"({len(node)}/{len(ticks)} parsed)"
        )
    if unreadable_node:
        print(f"  {'node cpu':22} !! unreadable on some ticks: {unreadable_node}")
    if not node:
        print(f"  {'node cpu':22} !! NO usable node CPU reading in the entire soak.")

    # Printed even when it passes. A signal only shown when it fails is a signal
    # nobody can confirm was read -- the same argument as the preflight job
    # printing OK lines rather than only failures.
    if flags.error is not None:
        print(f"  {'flags':22} !! UNREADABLE: {flags.error}")
    else:
        roster = ", ".join(sorted(flags.active)) if flags.active else "none"
        print(
            f"  {'flags':22} {flags.total} read (floor {flags.expected_floor}), not off: {roster}"
        )

    _report_opensearch_trend(ticks)

    verdict = evaluate_gate(ticks, flags=flags)

    # Every reason is printed, not just the first. A gate that reports one
    # failure invites fixing that one and re-running into the next.
    for failure in verdict.failures:
        print(f"\n  !! {failure.signal}: {failure.detail}")

    good = sum(1 for t in ticks if t.verdict == SUCCESSFUL)
    if verdict.passed:
        print(f"\nQUIET-BASELINE GATE: PASS ({good}/{len(ticks)} {SUCCESSFUL})")
    else:
        # The verdict tally used to be the whole headline, which now reads as a
        # contradiction: "FAIL (5/5 SUCCESSFUL)" is true but looks like a bug in
        # the gate. Lead with what failed.
        names = ", ".join(verdict.signals())
        print(f"\nQUIET-BASELINE GATE: FAIL on {len(verdict.signals())} signal(s): {names}")
        print(f"  (oracle verdict was {good}/{len(ticks)} {SUCCESSFUL})")
    return verdict.passed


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

    # Tick 0: read flag state BEFORE sampling, so the operator learns at second
    # three rather than at minute thirty-five that this run cannot certify
    # anything. It does NOT abort on a bad read, deliberately: `summarise`
    # reports every failing signal rather than only the first, and stopping here
    # would hide a 503 on /api/products behind a flag already known to be set.
    # The warning below says the gate will fail; Ctrl-C is the operator's.
    #
    # Read ONCE rather than per tick: each read stands up a port-forward, and
    # nothing is supposed to touch flags while this runs -- the injector that
    # would is not written yet (D-030). So a mid-soak flip is not directly
    # watched. Stated rather than implied: SEN-3's scope is "nothing is injected
    # at the start", not "nothing was injected during". D-030 requires a flagd
    # RESTART to propagate a flip, and the restart signals do gate on that.
    flag_script = str(pathlib.Path(__file__).resolve().with_name("flags.py"))
    flags = read_flag_state(sys.executable, flag_script)
    if flags.error is not None:
        print(f"flags at tick 0: UNREADABLE -- {flags.error}", flush=True)
    else:
        roster = ", ".join(sorted(flags.active)) if flags.active else "none"
        print(
            f"flags at tick 0: {flags.total} read "
            f"(floor {flags.expected_floor}), not off: {roster}",
            flush=True,
        )
    if flag_failures(flags):
        print(
            "  !! this run CANNOT certify a quiet baseline. Sampling anyway so the "
            "summary reports every signal; Ctrl-C if you would rather fix flag state first.",
            flush=True,
        )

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

    return EXIT_OK if summarise(ticks, flags) else EXIT_GATE_FAILED


if __name__ == "__main__":
    sys.exit(main())
