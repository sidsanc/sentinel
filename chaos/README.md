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
make cluster-up      # k3d cluster + pinned demo chart, with chaos/values-m1.yaml
make probe-route     # the oracle's ingress + self-check canary
make probe-check     # the oracle's route check (three-valued verdict)
make flags           # read flagd flag state, read-only
make shop-forward    # port-forward the store to :8080. NOT a measurement path.
make cluster-down    # delete the k3d cluster
```

The install is **not** chart defaults. `chaos/values-m1.yaml` overrides four of them and
`up.ps1` refuses to install without it (**D-029**). The oracle reaches the demo on
`127.0.0.1:18080`, around the control plane; `make shop-forward` goes *through* the API
server and must never be used to measure (**D-023**).

Chart pin: `open-telemetry/opentelemetry-demo` **0.42.6** (app 3.1.0). Confirmed
with `helm search repo` on 2026-10-27, not from memory.

k3s image pin: `rancher/k3s:v1.35.5-k3s1`. API bound to `127.0.0.1:6550`.
`chaos/up.ps1` refuses to helm-install unless kubectl's current context is
`k3d-sentinel` (a failed create once continued onto Docker Desktop Kubernetes).

Namespace: `otel-demo`. Sentinel's own namespace comes later.

## Flags: how to read them, and how to flip one

CONSTRAINTS #2: do not copy flag names from the docs page. Ask the running system.

**Read:** `make flags`. It asks flagd itself over OFREP
(`POST /ofrep/v1/evaluate/flags`, every flag in one call) and **cannot write**. Non-`off`
flags are printed first, because a non-`off` flag *is* a live injected fault.

It distinguishes five states that are easy to conflate, and only the first is
scoreable (**D-031**):

Rows are in precedence order: the first one that matches sets the exit code.

| State | Exit | Meaning |
|---|---|---|
| at least eighteen distinct flags, all `off` | 0 | the quiet baseline |
| no `flags` key, or an entry that is not an object | 2 | flagd answered something we do not understand |
| zero flags | 2 | the ConfigMap did not load at all; there is no ground truth to read |
| fewer than eighteen **distinct** flags | 2 | the ConfigMap loaded PARTIALLY; the absent flags are unknown, not off |
| any flag not `off`, on an otherwise full roster | 0 | readable, and **not** a quiet baseline -- see below |

Chart 0.42.6 defines eighteen flags, so an empty list is not a quiet demo -- it is an
unreadable one. `make flags` once printed *"Every flag is off; the demo is at its quiet
baseline"* and exited 0 for **every** unscoreable row above, not just the first. GLA-18 took
the two malformed cases off that list; SEN-3 took the short one.

The short-list row is the subtle one (**SEN-3**): *"every flag is off"* is **true** of a
three-flag answer from an eighteen-flag chart, and reassuring, and wrong. The fifteen that
did not load are not off, they are unknown, and one of them is `adFailure`. The count is
checked against a floor, not an equality -- a chart bump that adds flags is not a broken
install.

It counts **distinct keys**, not entries: eighteen copies of one flag, and eighteen entries
with no `key` at all, both cleared an entry-count floor and printed the all-clear sentence
until SEN-3's explainer pass ran them. What it still does **not** do is check the roster
against the eighteen recorded names, so a chart bump that *renames* a flag keeps the count
and loses the ground truth. That gap is **SEN-18**, and it is named here rather than implied.

The last row is deliberate. This exit code answers *"could flag state be read?"*, not
*"is the baseline quiet?"* — during an injection a live flag is the **correct** state and
`make flags` must not start failing then. Judging a live flag against the quiet baseline is
`chaos/soak.py`'s job, where it is a gate; this is a diagnostic. `make soak` reads flag
state at tick 0 via `python chaos/flags.py --json` and fails the gate on anything not `off`.

**There is no flags UI.** `flagd-ui` is deliberately not installed, so
`http://localhost:8080/feature` returns **503** — and the chart's own post-install
`NOTES.txt` still advertises it, wrongly. It was an unauthenticated writer to our fault
ground truth whose writes the apiserver audit log could never see, and its
`SECRET_KEY_BASE` is hardcoded in the public chart. See **D-030**.

**Flip a flag** — two steps, both required:

```bash
kubectl --context k3d-sentinel -n otel-demo edit configmap flagd-config
kubectl --context k3d-sentinel -n otel-demo rollout restart deploy/flagd
make flags    # confirm flagd actually serves the new variant
```

Verified 2026-11-24: **the ConfigMap edit alone never propagates.** flagd reads
`file:./etc/flagd/demo.flagd.json` on an *emptyDir* that the `init-config` initContainer
fills at pod start, so nothing changes until the pod restarts — measured at 75 s and it
would never have changed. `kubectl exec` is not an alternative: both containers are
distroless, with no shell.

Re-confirmed 2026-12-17 while demonstrating SEN-3: with the ConfigMap already patched to
`on`, OFREP still served every flag as `off` until the rollout restart.

**Without an editor.** `kubectl edit` needs a terminal, so a script or an agent wants a JSON
**merge** patch instead. Touch only the one key, or Helm's `managed-by` and
`meta.helm.sh/release-name` come off the object and the next `helm upgrade` behaves
differently:

```bash
kubectl --context k3d-sentinel -n otel-demo get configmap flagd-config \
  -o jsonpath='{.data.demo\.flagd\.json}' > before.json
# edit before.json, then wrap it as {"data": {"demo.flagd.json": "<the whole file>"}}
kubectl --context k3d-sentinel -n otel-demo patch configmap flagd-config \
  --type merge --patch-file patch.json
kubectl --context k3d-sentinel -n otel-demo rollout restart deploy/flagd
```

Do **not** reach for `kubectl create configmap --dry-run=client -o yaml | kubectl apply -f -`
here: it rebuilds the object and drops those labels. To restore afterwards, patch the
*original bytes* back rather than re-serialising — `json.dumps` writes no trailing newline
and the chart's value has one, so a round-trip that looks identical is not.

The eighteen flag names on chart 0.42.6 are recorded in `OPEN_QUESTIONS.md`
(read 2026-10-27 from the live configmap; re-confirmed 2026-11-24 via OFREP). Re-read if
the pin moves.

## Not in this slice

Chaos Mesh, the SLO oracle, no-op/baseline arms, `ground_truth`, leakage, RCAEval.
Those are later PRs. Do not inject Chaos Mesh faults as scored recoveries.
