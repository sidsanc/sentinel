# chaos/ — the ruler (M1)

The OpenTelemetry demo on k3d is the system Sentinel will operate. This directory
grows the injector, oracle, control arms, leakage scanner and RCAEval adapter.
This first slice is only the cluster.

## Prerequisites

- Docker Desktop running
- `kubectl` on PATH
- `k3d` and `helm` on PATH, or binaries in `%LOCALAPPDATA%\sentinel-tools`
  (k3d v5.9.0 and Helm v3.17.3 were verified there on this host)

## Commands

```bash
make cluster-up      # k3d cluster + pinned demo chart
make shop-forward    # port-forward the store to :8080 (leave running)
make cluster-down    # delete the k3d cluster
```

Chart pin: `open-telemetry/opentelemetry-demo` **0.42.6** (app 3.1.0). Confirmed
with `helm search repo` on 2026-10-27, not from memory.

k3s image pin: `rancher/k3s:v1.35.5-k3s1`. API bound to `127.0.0.1:6550`.
`chaos/up.ps1` refuses to helm-install unless kubectl's current context is
`k3d-sentinel` (a failed create once continued onto Docker Desktop Kubernetes).

Namespace: `otel-demo`. Sentinel's own namespace comes later.

## Confirm flags against the running shop

CONSTRAINTS #2: do not copy flag names from the docs page. After `make shop-forward`:

- Store: http://localhost:8080/
- Feature flags UI: http://localhost:8080/feature
- Or: `kubectl -n otel-demo get configmap flagd-config -o yaml`

Names that exist on chart 0.42.6 are recorded in `OPEN_QUESTIONS.md` (eighteen flags,
read 2026-10-27 from the live configmap and Flagd-ui). Re-read if the pin moves.

## Not in this slice

Chaos Mesh, the SLO oracle, no-op/baseline arms, `ground_truth`, leakage, RCAEval.
Those are later PRs. Do not inject Chaos Mesh faults as scored recoveries.
