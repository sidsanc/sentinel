# Rollback

How to undo things. **Maintained incrementally, never written retrospectively.**

## Why this file exists now, while rollback is still trivial

Today reversing anything is easy: stop the containers, revert the commit. Writing that down
feels like bureaucracy.

It is not, because **rollback complexity accrues silently**, one milestone at a time:

| Milestone | What becomes hard to reverse |
|---|---|
| M1 | ~50 GB of benchmark data; k3d cluster state |
| M3 | Postgres checkpointer — real agent state now lives in the DB |
| M4 | Embeddings — re-embedding costs money and hours |
| M6 | **Temporal workflow histories** — in-flight workflows replay against new code and fail non-deterministically. Reverting code is not enough. |
| M6 | Append-only audit log — irreversible *by design*. Moved ahead of write access (plan v2.1). |
| M8 | Cloud account state (EKS, registry, secrets) — `terraform destroy` is the reversal |

Each of those is cheap to document on the day it is built and expensive to reconstruct
later. The asymmetry is the whole argument: ~2 minutes per risky change now, versus an
archaeology session at M6 with in-flight workflows and no notes.

There is also a timing problem. You need this file exactly when you are least able to write
it — mid-incident, at speed, under pressure. Which is precisely the argument Sentinel itself
makes for runbooks.

## The rule

> **Any change that alters schema, adds persistent state, or changes an external contract
> must add its reversal here, in the same commit.**

Not "before release". Not "when we get to it". Same commit, or the change is not done.
This is constraint #10 in `CONSTRAINTS.md`.

---

## Current state: M0, plus an optional local k3d shop (M1 in progress)

Compose (Postgres, Jaeger, the API) is still reversible in under a minute. The k3d
cluster, once created, is local Docker state — not cloud — and is deleted with one
command. RCAEval dumps (~50 GB) are not in this slice yet.

### Undo the k3d cluster (M1)

```bash
make cluster-down
```

That is `k3d cluster delete sentinel`. The OpenTelemetry demo, its volumes, and any
in-cluster injector state go with it. Recreate with `make cluster-up` (pinned chart
0.42.6). There is no production data in this cluster.

### Undo a code change

```bash
git revert <sha>          # preferred - keeps history honest
docker compose up -d --build app
```

### Reset the database completely

```bash
docker compose down -v    # -v drops the pgdata volume
make up                   # recreates and re-migrates from scratch
```

Safe today: the only data is alerts and investigations you generated yourself.

### Roll back a migration

```bash
docker compose exec -T postgres psql -U sentinel -d sentinel \
  -f /dev/stdin < migrations/001_init.down.sql
```

Then delete the row from `schema_migrations` so it re-applies:

```sql
delete from schema_migrations where version = '001_init';
```

### Revert the model

Set `SENTINEL_PRIMARY_MODEL` in `.env` and recreate:

```bash
docker compose up -d --force-recreate app
```

No code change needed — that is the point of L1. Run `make preflight` first to confirm the
model you are switching to actually exists.

### If the primary provider is down

Nothing to do. The fallback answers automatically. Confirm with `make fallback-rate` and
the `fallback_used` field on the investigation, **not** the status code and **not** by
comparing model names — a healthy primary already differs from its own request by a prefix
(D-014). A dead primary still returns `200`.

---

## Per-change reversal log

Newest first. One entry per irreversible-ish change.

### 2026-11-24 · The demo's install pinned by a values file; flagd-ui removed; cluster recreated
**Change:** `chaos/values-m1.yaml` (new — load generator off, flagd `cpu: 500m`,
`flagd.sidecarContainers: []`, opensearch `2Gi`), `chaos/up.ps1` (passes `--values`, fatal
if absent; `--kubeconfig-merge-default`), `chaos/flags.py` (new, read-only), `Makefile`
(`flags` target; format gate widened to `chaos`), `Dockerfile` + `docker-compose.yml`
(`chaos/` into the dev stage so the typecheck gate can read it). No schema change and no
migration.
**Reversal:** `git revert` the commit, then **recreate the cluster** — a revert does not
touch a running release:
```bash
make cluster-down && make cluster-up && make probe-route
```
A `helm upgrade` back to chart defaults would also work but is **not** advised: it
reinstates flagd-ui, i.e. an unauthenticated writer to the fault ground truth (D-030).
**What can go wrong, and how it shows:**
- **Reverting the file but not reinstalling leaves the cluster as it is.** Helm state is
  not in git. `make flags` and `kubectl -n otel-demo get deploy flagd -o jsonpath=...` are
  the ground truth for what is actually running; the repo is not.
- **`/feature/` returns 503 by design.** The chart's own `NOTES.txt` still advertises a
  "Feature Flags UI" after install — that text is static and now wrong. If you want flag
  state, `make flags`. Do not reinstall flagd-ui to make the 503 go away.
- **Flipping a flag now needs a restart.** Editing `configmap/flagd-config` alone changes
  nothing — verified, 75 s and never. Follow it with
  `kubectl -n otel-demo rollout restart deploy/flagd`. If an injected fault appears to do
  nothing, check this before suspecting the fault.
- **The cluster recreate is the only way to unbind a host port.** `k3d` has no
  `--port-remove`. It reinstalls the demo (several minutes) and discards cluster state,
  including flag state and any in-cluster injector state. There is no production data here.
- **`make cluster-up` now rewrites your default kubeconfig's current context** to
  `k3d-sentinel` (that is the `--kubeconfig-merge-default` fix). If you were pointing
  `kubectl` elsewhere, it has moved.

### 2026-11-23 · The recovery oracle's route: k3d host port, two Ingresses, a canary namespace
**Change:** `chaos/k3d.yaml` (a `ports:` entry `127.0.0.1:18080:80` on the loadbalancer),
`chaos/probe-ingress.yaml` (Ingress `sentinel-probe` in `otel-demo`),
`chaos/probe-canary.yaml` (namespace `sentinel-probe`, a `PriorityClass`, a Deployment, a
Service, an Ingress), `chaos/probe_check.py`, `tests/test_probe_check.py`, `Makefile`,
`pyproject.toml`. No schema change and no migration.
**Reversal:** `git revert` the commit, then remove the cluster objects, which a revert
does **not** touch:
```bash
kubectl --context k3d-sentinel -n otel-demo delete ingress sentinel-probe
kubectl --context k3d-sentinel delete namespace sentinel-probe
kubectl --context k3d-sentinel delete priorityclass sentinel-probe-critical
```
**What can go wrong, and how it shows:**
- **The host port cannot be removed from a running cluster.** `k3d` has no
  `--port-remove`; `k3d cluster edit --port-add` only adds. The only reversal for the
  port mapping is `make cluster-down && make cluster-up`, which reinstalls the demo
  (several minutes) and loses cluster state. Budget for that rather than discovering it.
- **The running LB binds `0.0.0.0:18080`, not loopback**, because the port was added with
  `--port-add` rather than at create time. `chaos/k3d.yaml` is correct for a fresh
  create. Until recreated, the demo store *and the flagd UI at `/feature/`* are reachable
  from the LAN — i.e. the injector's mechanism is writable by anyone on the network.
  Recreate the cluster before any scored run.
- **Deleting the `sentinel-probe` namespace while the oracle is running** makes every
  verdict `INCONCLUSIVE` rather than failing loudly, because that is the designed
  response to a dead canary. If verdicts suddenly go all-inconclusive, check the canary
  before suspecting the demo.
- Reverting only the code and leaving the Ingresses in place is harmless but confusing:
  `:18080` keeps serving the store with nothing to check it.

### 2026-10-21 · Dockerfile split into dev/runtime, non-root, lockfile enforced, ports on loopback
**Change:** `Dockerfile` (stages `base`, `dev`, `runtime`; `COPY uv.lock`; `uv sync --locked`;
user 10001), `docker-compose.yml` (`target: dev`; ports bound to 127.0.0.1).
**Reversal:** `git revert` the commit, then `docker compose up -d --build`.
**What can go wrong, and how it shows:**
- **A stale lock now fails the build.** After editing dependencies in `pyproject.toml` you
  must run `uv lock` and commit `uv.lock`, or `docker compose build` stops with "lockfile needs
  to be updated". That is the intended behaviour; do not "fix" it by dropping `--locked`.
- **Reaching a service from another machine no longer works.** Ports are loopback only. If you
  genuinely need it (a phone, a second laptop), change the binding deliberately, and
  remember the API is unauthenticated and spends the provider quota.
- **File ownership.** The container user is uid 10001. A bind-mounted directory that the
  container must write to needs to be writable by it; on Docker Desktop this has not been a
  problem, on a Linux host it may be.
**Re-check after:** `docker compose up -d --build && make check-docker`.

### 2026-10-21 · test suite moves to a ``sentinel_test`` database
**Change:** `make test-docker` targets `.../sentinel_test` (created on demand by the suite);
the suite refuses to run against any database not named `test` or ending `_test`.
**Reversal:** `git revert` the commit. To remove the database:
`docker compose exec postgres psql -U sentinel -d postgres -c "drop database sentinel_test"`.
No application schema or data is involved.
**Watch for:** anyone who runs `SENTINEL_TEST_DATABASE_URL` against the dev database by hand
will now get a refusal. That is the point; do not weaken it to make a run pass.

### 2026-10-21 · ``004_fallback_used`` — investigations gain `fallback_used`
**Change:** `migrations/004_fallback_used.sql`; the API, span and log now carry the flag; `make fallback-rate` added.
**Reversal:** revert the commit, then apply `migrations/004_fallback_used.down.sql` by hand and
`delete from schema_migrations where version = '004_fallback_used';` (code first, as for 002).
**Lossy:** which answers came from the fallback is forgotten, and with it the only queryable
record that the primary was ever down.
**Backfill caveat:** existing `ollama/%` rows were marked as fallback answers. True today
because the primary has always been a hosted model; it is a statement about history, not a
measurement.
**Re-check after:** `make up && make check-docker`, then `make fallback-rate`.

### 2026-10-21 · `003_honest_cost_and_attempts` — nullable cost, failed-attempt rows
**Change:** `investigations.cost_microdollars` becomes nullable; adds `cost_source`,
`outcome`, `error`, `finish_reason`; a check that a failed row carries no cost.
**Reversal:** code first, then schema, as for 002. Revert the commit, then:

```bash
docker compose exec -T postgres psql -U sentinel -d sentinel \
  -f /dev/stdin < migrations/003_honest_cost_and_attempts.down.sql
```

```sql
delete from schema_migrations where version = '003_honest_cost_and_attempts';
```

**This reversal is lossy and the loss matters.** It deletes every `failed` row, because the
old schema cannot represent a failure, and it rewrites every unknown cost to 0, which is
exactly the unknown-equals-free conflation this migration removed. After reverting, cost
totals undercount again and nothing says so. Do not revert this to "fix" a problem without
first deciding that you are willing to trust those totals.
**Risk:** low today (only locally generated data); rises once M3 stores real incident cost.
**Re-check after:** `make up && make check-docker`, then one live `make smoke`.

### 2026-10-21 · alert identity derived from `fingerprint` + `starts_at`
**Change:** `POST /alerts` accepts two optional fields, `fingerprint` and `starts_at`; when
both are present and no `run_id` is given, `run_id` is a uuid5 of (source, fingerprint,
starts_at in UTC). No schema change.
**Reversal:** `git revert` the commit. Callers that send only the old fields are unaffected.
**What does not undo cleanly:** run_ids already stored were derived, and a reverted API will
give a redelivery of those alerts a random id, so they stop deduplicating. Harmless at M0
(no one depends on it yet), but from M1 on, alerts are ground-truth-linked and this would
split an incident in two.
**Never change:** `_IDENTITY_NAMESPACE` in `models.py`. Doing so re-keys every stored alert.
**Re-check after:** `make check-docker`.

### 2026-10-21 · `002_alert_status` — alerts gain `status` and `claimed_at`
**Change:** `migrations/002_alert_status.sql`, with the API changes that read and write it.
**Reversal:** code first, then schema. Revert the commit (the old handler does not know the
columns exist, so it keeps working once they are gone), then apply the down-migration by hand:

```bash
docker compose exec -T postgres psql -U sentinel -d sentinel \
  -f /dev/stdin < migrations/002_alert_status.down.sql
```

```sql
delete from schema_migrations where version = '002_alert_status';
```

Doing it in the other order leaves a running handler that selects a column which no longer
exists, and every request fails.
**Risk:** low. Lossy only in that "which alerts were stranded by the old retry bug" is
forgotten. No in-flight state to reconcile: an alert caught mid-claim simply reverts to the
old behaviour of being treated as finished.
**Re-check after:** `make up && make check-docker`.

### 2026-08-30 · `001_init` down-migration added
**Change:** added `migrations/001_init.down.sql`.
**Reversal:** see "Roll back a migration" above.
**Risk:** none — drops tables that hold only locally generated data.
**Re-check after:** `make up && make check-docker`.

### 2026-08-30 · primary model → `groq/openai/gpt-oss-120b`
**Change:** `SENTINEL_PRIMARY_MODEL` in `config.py` and `.env.example`.
**Reversal:** set the variable back; recreate the app container. No code change.
**Risk:** low. Worst case the primary fails and the fallback serves, degrading latency and
quality but not availability.
**Re-check after:** `make smoke` — confirm the `model` field, not just a `200`.

---

## Reversal templates for what is coming

Written now, filled in when each lands.

**M3 — checkpointer.** Agent state moves into Postgres. A schema change mid-run orphans
live checkpoints. Reversal must state: which checkpoint rows to purge, and whether an
in-flight run can resume or must be abandoned.

**M6 — Temporal.** The hard one. Reverting a workflow definition while executions are
in-flight causes non-deterministic replay failures. Reversal must cover: draining or
terminating in-flight workflows, workflow versioning, and whether the idempotency ledger
must be reconciled after. **Do not deploy a workflow change without this section filled in.**

**M6 — audit log.** Append-only on purpose. There is no reversal, only compensation: a
correcting entry that references the one being corrected. Say so explicitly rather than
implying it can be undone. (v2 placed this at M9; v2.1 moved it ahead of write access.)

**M8 — cloud.** `terraform destroy` is the reversal. The session bill must be written down
before destroy, or the cost of a demo is a guess.
