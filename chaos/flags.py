#!/usr/bin/env python3
"""Read flagd's flag state. Read-only, and the only supported way to look.

Why this exists: the OpenTelemetry demo's flagd-ui is deliberately not installed
(chaos/values-m1.yaml explains why -- it is an unauthenticated writer to our
fault ground truth and its signing key is public in the chart). Flag state is
the ground truth for every injected fault, so it still has to be readable, and
it has to be readable without a component that can also change it.

This asks flagd itself, over OFREP, and never writes. Verified against flagd
v0.16.0 on 2026-11-24: POST /ofrep/v1/evaluate/flags returns every flag in one
call, as {"flags": [{"key", "variant", "value", "reason"}, ...]}.

It reaches flagd through `kubectl port-forward`, i.e. through the API server.
That is fine here and NOT fine for the recovery oracle: this is a human
diagnostic, not a measurement. The oracle uses chaos/probe_check.py, which goes
around the control plane on purpose (D-023).

To CHANGE a flag there is no API: edit configmap/flagd-config, then
`kubectl -n otel-demo rollout restart deploy/flagd`. Verified 2026-11-24 that
the ConfigMap edit alone does not propagate -- flagd reads a copy the
init-config initContainer makes into an emptyDir at pod start.

## Why "no flags" is an error and not a quiet baseline

Four states are easy to conflate and must not be:

  every flag off   at least EXPECTED_FLAG_FLOOR distinct flags, every one of
                   them off. The quiet baseline. Scoreable. "At least that
                   many, all off" rather than "all of them": this file counts,
                   it does not check the roster against the recorded names.
                   A chart bump that RENAMES a flag keeps the count and loses
                   the ground truth, and that gap is SEN-18, not this.
  too few flags    flagd named too few distinct flags, so its ConfigMap loaded
                   PARTIALLY. Every flag present is off and every flag absent
                   is unknown. NOT scoreable.
  zero flags       flagd answered with an empty list. Its ConfigMap did not
                   load at all, so there is no ground truth to read. NOT
                   scoreable.
  no `flags` key   flagd answered something we do not understand. NOT scoreable.

The first prints the reassuring message; the other three must not, and none of
them exits 0. Collapsing them is the most dangerous output this file can
produce, because a scored run that believes it is on a quiet baseline when flag
state is unreadable is measuring something nobody can name afterwards.

The short-list state is the subtle one, and it is why a count alone is not
enough. "Every flag I can see is off" is TRUE of a three-flag answer from an
eighteen-flag chart, and reassuring, and wrong: the fifteen flags that did not
load are not off, they are unknown, and one of them is `adFailure`. SEN-3.
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Final, NoReturn

CONTEXT: Final = "k3d-sentinel"
NAMESPACE: Final = "otel-demo"
SERVICE: Final = "svc/flagd"
OFREP_PORT: Final = 8016
OFREP_PATH: Final = "/ofrep/v1/evaluate/flags"
OFF_VARIANT: Final = "off"
READY_TIMEOUT_S: Final = 25.0

# How many flags the pinned chart defines. A FLOOR, not an equality: a chart
# bump may add flags and that is not a failure, while losing them is. Verified
# against chart 0.42.6 (BUILD_LOG 2026-11-23: `make flags` on the fresh
# install -- 18 flags, all off). The names are recorded in OPEN_QUESTIONS.md and
# NOTHING HERE READS THEM: this is a count of distinct keys, not a roster check.
# SEN-18 owns the roster.
# Pinned here rather than read from the chart because the whole point is to
# catch the install disagreeing with what was recorded; reading it from the
# same place that went wrong would agree with itself. SEN-2 owns the live read.
EXPECTED_FLAG_FLOOR: Final = 18

# Shown when a flag entry has no readable key. `format(None, '36')` raises.
NO_KEY_PLACEHOLDER: Final = "<no key>"

EXIT_OK: Final = 0
EXIT_UNREACHABLE: Final = 2
EXIT_USAGE: Final = 3


class MalformedOfrepResponseError(Exception):
    """flagd answered, but not with a flag list that can be trusted."""


class UsageExitParser(argparse.ArgumentParser):
    """argparse exits 2 on a bad argument, and here 2 means "flag state unreadable".

    Left alone, `python chaos/flags.py --typo` would exit `EXIT_UNREACHABLE` and
    read as a broken cluster. `probe_check.py` pins the same distinction with
    `test_bad_base_url_is_a_usage_error_not_inconclusive` and the comment
    "Reporting it as 2 would blame the cluster for a typo." Operator error is 3.
    """

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


def _free_port() -> int:
    """Ask the OS for an unused port, so two of these can run at once."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def read_flags(local_port: int) -> list[dict[str, Any]]:
    """POST the OFREP bulk-evaluate endpoint. Raises on failure.

    A response with no `flags` key raises rather than returning []. The previous
    `payload.get("flags", [])` turned "flagd told us nothing" into "nothing is
    set", and the caller then printed the quiet-baseline message. See the module
    docstring: those are different states and only one of them is scoreable.
    """
    url = f"http://127.0.0.1:{local_port}{OFREP_PATH}"
    body = json.dumps({"context": {"targetingKey": "sentinel-flags-reader"}}).encode()
    request = urllib.request.Request(  # noqa: S310 - literal http:// to loopback, built above
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - same URL
        payload: Any = json.load(response)

    if not isinstance(payload, dict):
        raise MalformedOfrepResponseError(
            f"OFREP response was {type(payload).__name__}, expected a JSON object"
        )
    if "flags" not in payload:
        raise MalformedOfrepResponseError(
            f"OFREP response has no 'flags' key (keys: {sorted(map(str, payload))!r})"
        )
    raw: Any = payload["flags"]
    if not isinstance(raw, list):
        raise MalformedOfrepResponseError(f"'flags' was {type(raw).__name__}, expected a list")
    # The elements are checked too, not just the container. `{"flags": ["a"]}`
    # passes every container check and then dies in flag_key with
    # AttributeError: 'str' object has no attribute 'get' -- the same class of
    # bug as the one this function exists to stop, one level down.
    bad = [type(entry).__name__ for entry in raw if not isinstance(entry, dict)]
    if bad:
        raise MalformedOfrepResponseError(
            f"'flags' held {len(bad)} non-object entr{'y' if len(bad) == 1 else 'ies'} "
            f"({sorted(set(bad))!r}), expected objects"
        )
    return list(raw)


def distinct_keys(flags: list[dict[str, Any]]) -> int:
    """How many DIFFERENT flags flagd named. The floor is compared against this.

    Counting entries would let eighteen copies of one flag clear an eighteen-flag
    floor, and eighteen entries with no `key` at all clear it too -- both verified
    to exit 0 and print the quiet-baseline sentence before this existed. Found by
    SEN-3's explainer pass.

    Keyless entries collapse onto NO_KEY_PLACEHOLDER and therefore count as one
    between them, which is the useful direction: a payload of anonymous entries
    cannot reach the floor.
    """
    return len({flag_key(flag) for flag in flags})


def flag_key(flag: dict[str, Any]) -> str:
    """A displayable key, even when the payload omits one.

    `format(None, '36')` raises TypeError, so one malformed entry used to crash
    the entire report. mypy --strict cannot catch that: the payload is
    dict[str, Any] by construction, because it comes off the wire.
    """
    key = flag.get("key")
    return str(key) if key is not None else NO_KEY_PLACEHOLDER


def partition_flags(
    flags: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split into (active, off), each sorted by key.

    A flag counts as active unless its variant is exactly "off". An entry whose
    variant is missing or unreadable is therefore ACTIVE, deliberately: an
    unreadable variant must never be assumed quiet.
    """
    active = sorted((f for f in flags if f.get("variant") != OFF_VARIANT), key=flag_key)
    quiet = sorted((f for f in flags if f.get("variant") == OFF_VARIANT), key=flag_key)
    return active, quiet


def render(flags: list[dict[str, Any]], *, expected_floor: int = EXPECTED_FLAG_FLOOR) -> list[str]:
    """The report as lines. Pure, so it is testable with no cluster and no network.

    `expected_floor` is a keyword argument rather than a constant read inside so
    that a test can pin the comparison without pinning the chart's flag count.
    """
    active, quiet = partition_flags(flags)
    named = distinct_keys(flags)
    short = 0 < named < expected_floor
    lines = [f"flagd on {CONTEXT}/{NAMESPACE}: {len(flags)} flags ({named} distinct)", ""]

    if not flags:
        lines += [
            "  !! flagd returned ZERO flags. This is NOT the quiet baseline.",
            "     The demo chart defines flags in configmap/flagd-config, so an empty",
            "     list means that ConfigMap did not load. There is no ground truth to",
            "     read here, and a run scored against it is uninterpretable.",
        ]
        return lines

    if short:
        # Deliberately ABOVE the active/off report, and deliberately not
        # suppressing it: the operator still wants to see what did load, but
        # must not read "all off" off the bottom of a partial answer.
        missing = expected_floor - named
        lines += [
            f"  !! flagd named {named} distinct flags; the chart defines at least "
            f"{expected_floor}.",
            f"     {missing} flag(s) did NOT load. They are not off -- they are UNKNOWN,",
            "     and the roster below is therefore a partial answer. This is NOT the",
            "     quiet baseline, whatever every flag that did load says.",
            "",
        ]

    if active:
        # Printed first and loudly: a non-off flag IS an injected fault. A run
        # that believes it is measuring a quiet baseline with one of these set
        # is measuring something else entirely.
        lines.append(f"  NOT OFF -- these are live injected faults ({len(active)}):")
        lines += [
            f"    {flag_key(flag):36} variant={flag.get('variant')!r:10} "
            f"value={flag.get('value')!r} reason={flag.get('reason')}"
            for flag in active
        ]
    elif short:
        # NOT the quiet-baseline sentence. "Every flag is off" is true of the
        # three flags that loaded and says nothing about the fifteen that did
        # not, and a human skimming for that sentence will take it as the all
        # clear. The warning above is not enough on its own: it is the summary
        # line people read. SEN-3.
        lines.append(
            f"  NOT OFF: none OF THE {named} THAT LOADED. "
            "The rest are unknown, so this is not a baseline."
        )
    else:
        lines.append("  NOT OFF: none. Every flag is off; the demo is at its quiet baseline.")

    lines += ["", f"  off ({len(quiet)}): " + ", ".join(flag_key(f) for f in quiet)]
    return lines


def exit_code_for(flags: list[dict[str, Any]], *, expected_floor: int = EXPECTED_FLAG_FLOOR) -> int:
    """Too few flags is not a quiet baseline, so it must not exit 0.

    A pure function because it is a contract other things branch on, and a
    contract that can only be exercised by standing up a port-forward is a
    contract nothing tests.

    Zero flags and a short list both land here. They print differently, because
    the diagnosis differs -- ConfigMap absent versus ConfigMap truncated -- but
    neither is scoreable, so neither exits 0.

    A flag that is ON still exits 0, deliberately. This exit code answers "could
    flag state be read?", not "is the baseline quiet?" -- during an injection a
    live flag is the correct state, and `make flags` must not start failing then.
    Judging a live flag against the quiet baseline is `chaos/soak.py`'s job, and
    it is a gate; this is a diagnostic. Pinned by
    `test_invariant_a_live_flag_is_readable_state_not_a_read_failure`.
    """
    return EXIT_OK if distinct_keys(flags) >= expected_floor else EXIT_UNREACHABLE


def main(argv: list[str] | None = None) -> int:
    parser = UsageExitParser(
        description="Read flagd's flag state over OFREP. Read-only; this never writes."
    )
    # argparse gives --help for free and makes an unknown argument exit 3 with a
    # message, consistent with probe_check.py and soak.py. The previous
    # hand-rolled check made `--help` itself a usage error.
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the raw flag state as JSON instead of the human report, "
        "for another tool to read (chaos/soak.py does this at tick 0)",
    )
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    kubectl = shutil.which("kubectl")
    if kubectl is None:
        print("kubectl is not on PATH", file=sys.stderr)
        return EXIT_USAGE

    port = _free_port()
    forward = subprocess.Popen(  # noqa: S603 - fixed argv, no shell, absolute kubectl path
        [
            kubectl,
            "--context",
            CONTEXT,
            "--namespace",
            NAMESPACE,
            "port-forward",
            SERVICE,
            f"{port}:{OFREP_PORT}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + READY_TIMEOUT_S
        flags: list[dict[str, Any]] | None = None
        last_error = "timed out before flagd answered"
        while time.monotonic() < deadline:
            if forward.poll() is not None:
                stderr = (forward.stderr.read().decode() if forward.stderr else "").strip()
                print(f"port-forward to {SERVICE} exited: {stderr or 'no output'}", file=sys.stderr)
                return EXIT_UNREACHABLE
            time.sleep(0.5)
            try:
                flags = read_flags(port)
                break
            except MalformedOfrepResponseError as exc:
                # Not retried: flagd answered and we did not understand it.
                # Retrying would only delay the same answer.
                print(f"flagd answered OFREP with something unusable: {exc}", file=sys.stderr)
                return EXIT_UNREACHABLE
            except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
        if flags is None:
            print(f"flagd did not answer OFREP: {last_error}", file=sys.stderr)
            return EXIT_UNREACHABLE
    finally:
        forward.terminate()
        try:
            forward.wait(timeout=5)
        except subprocess.TimeoutExpired:
            forward.kill()

    if args.json:
        # Both the floor and the active/off split travel WITH the data, already
        # decided here. A reader that kept its own copy of the chart's flag count
        # could drift from this one, and a reader that re-derived "active" would
        # be a second copy of partition_flags' rule -- that an unreadable variant
        # counts as ACTIVE is the kind of rule that gets re-implemented as
        # `variant == "on"` and silently inverts. One definition, shipped.
        # The human report is suppressed rather than interleaved: stdout must parse.
        active, _ = partition_flags(flags)
        json.dump(
            {
                # DISTINCT keys, not entries -- see distinct_keys. The reader
                # compares this against expected_floor, so it has to be the same
                # number this file compares.
                "total": distinct_keys(flags),
                "active": [flag_key(f) for f in active],
                "expected_floor": EXPECTED_FLAG_FLOOR,
            },
            sys.stdout,
        )
        sys.stdout.write("\n")
    else:
        for line in render(flags):
            print(line)
    return exit_code_for(flags)


if __name__ == "__main__":
    sys.exit(main())
