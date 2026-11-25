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
"""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Final

CONTEXT: Final = "k3d-sentinel"
NAMESPACE: Final = "otel-demo"
SERVICE: Final = "svc/flagd"
OFREP_PORT: Final = 8016
OFREP_PATH: Final = "/ofrep/v1/evaluate/flags"
OFF_VARIANT: Final = "off"
READY_TIMEOUT_S: Final = 25.0

EXIT_OK: Final = 0
EXIT_UNREACHABLE: Final = 2
EXIT_USAGE: Final = 3


def _free_port() -> int:
    """Ask the OS for an unused port, so two of these can run at once."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def read_flags(local_port: int) -> list[dict[str, Any]]:
    """POST the OFREP bulk-evaluate endpoint. Raises on failure."""
    url = f"http://127.0.0.1:{local_port}{OFREP_PATH}"
    body = json.dumps({"context": {"targetingKey": "sentinel-flags-reader"}}).encode()
    request = urllib.request.Request(  # noqa: S310 - literal http:// to loopback, built above
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - same URL
        payload: dict[str, Any] = json.load(response)
    flags: list[dict[str, Any]] = payload.get("flags", [])
    return flags


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args:
        print(f"usage: python chaos/flags.py   (no arguments; got {args!r})", file=sys.stderr)
        return EXIT_USAGE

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

    def by_key(flag: dict[str, Any]) -> str:
        return str(flag.get("key"))

    active = sorted((f for f in flags if f.get("variant") != OFF_VARIANT), key=by_key)
    quiet = sorted((f for f in flags if f.get("variant") == OFF_VARIANT), key=by_key)

    print(f"flagd on {CONTEXT}/{NAMESPACE}: {len(flags)} flags")
    print()
    if active:
        # Printed first and loudly: a non-off flag IS an injected fault. A run
        # that believes it is measuring a quiet baseline with one of these set
        # is measuring something else entirely.
        print(f"  NOT OFF -- these are live injected faults ({len(active)}):")
        for flag in active:
            print(
                f"    {flag.get('key'):36} variant={flag.get('variant')!r:10} "
                f"value={flag.get('value')!r} reason={flag.get('reason')}"
            )
    else:
        print("  NOT OFF: none. Every flag is off; the demo is at its quiet baseline.")
    print()
    print(f"  off ({len(quiet)}): " + ", ".join(str(f.get("key")) for f in quiet))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
