# Sentinel

An always-on operator for a Kubernetes service. When something breaks, an on-call engineer
pieces the cause together from metrics, logs, traces, cluster state and recent deploys,
then fixes it and checks the fix held — usually under time pressure. Sentinel does that
loop: it ranks causes with evidence, proposes a fix, executes it only after a human
approves, and proves the service recovered with an independent health probe, rolling back
if it did not.

**Status: M0 of 11 done — walking skeleton. M1 (the ruler) is next.** There is no
intelligence yet, by design. The plan of record is v2.1 (`docs/PLAN.md`, D-008 then
D-020). New here? Read [`docs/EXPLAIN-M0.md`](docs/EXPLAIN-M0.md).

## What works today

One alert in, one hypothesis out, fully wired end to end:

```mermaid
flowchart LR
    A[POST /alerts] --> B[validate<br/>AlertIn]
    B --> C[derive run_id from<br/>source + fingerprint + starts_at]
    C --> D[(claim: received to<br/>investigating, or take over a lease)]
    D -->|owned| E[release the DB connection]
    E --> F[ask model<br/>llm.complete]
    F --> G[(record attempt + cost<br/>mark investigated)]
    D -->|already done| H[return existing]
    D -->|in flight| H
    F -.on failure.-> I[(release back to received)]
    G --> H
    F -.span.-> T[Jaeger]
    A -.span.-> T
```

## Quickstart

```bash
cp .env.example .env          # add a real GROQ_API_KEY (optional — see below)
make up                       # Postgres + Jaeger + API + migrations
make smoke                    # send one alert
make trace                    # trace UI at :16686
```

The shop Sentinel will operate is a separate cluster:

```bash
make cluster-up               # k3d + pinned OpenTelemetry demo (needs Docker)
make shop-forward             # store at :8080; flags at /feature/ — leave running
```

Do not helm-install onto Docker Desktop Kubernetes. `chaos/up.ps1` refuses any
kubectl context other than `k3d-sentinel`. Flag names live in `OPEN_QUESTIONS.md`,
read from the running flagd config, not from a docs page.

Without any API key it still runs, provided `ollama pull llama3.2` has been done: the
primary model fails and the fallback answers. That is worth watching once — the response
and the `llm.complete` span both set `fallback_used: true`. Comparing `model` to the
request name is not a check: a healthy Groq primary already answers under a different
prefix. `make fallback-rate` is the dead-primary check. Most people never see their
failover actually fire.

Both models are open weights. The split is large-hosted against small-local, not open
against closed — an open model on a priced endpoint is what makes the cost path real.
Swapping either is an environment variable, never a code change.

Tests run in the container against a **separate** `sentinel_test` database, never the
dev one:

```bash
make test-docker
make check-docker        # lint + mypy --strict + preflight + tests
```

`make test` runs them on the host with a throwaway Postgres via testcontainers. On
Windows machines where Application Control blocks unsigned native DLLs, LiteLLM cannot
import on the host at all — use `make test-docker` / `make check-docker` there.

## The M0 gate

> You can point at the trace and state the cost of that single request in dollars.

**Met.** One request on `groq/openai/gpt-oss-120b`, 146 in / 260 out tokens:
**178 microdollars ($0.000178), 811 ms** — the same three numbers in the API response,
the `investigations` row, and the `llm.complete` span in Jaeger.

`make smoke` returns `total_cost_microdollars`; 1,000,000 = $1.00. Cost is stored as an
integer because summing floats loses cents across a benchmark run.

Both models are open weights. The split is large-hosted (Groq) versus small-local
(Ollama) — not open versus closed. See `docs/PLAN.md` § *A note on models*.

## Invariants under test

| Invariant | Test |
|---|---|
| The alert survives total failure of the model call | `tests/test_invariant_alert_survives_model_failure.py` |
| A failed delivery is retriable; the retry reaches the model | `tests/test_invariant_failed_delivery_is_retriable.py` |
| Duplicate delivery yields one incident and one model call | `tests/test_invariant_delivery_is_idempotent.py` |
| Identity is the alert's, not a caller-supplied UUID | `tests/test_invariant_delivery_identity.py` |
| Every recorded cost is honest (unknown ≠ free) | `tests/test_invariant_cost_is_honest.py` |
| No connection is held across the model call | `tests/test_invariant_no_connection_held_during_model_call.py` |
| Fallback is an explicit signal | `tests/test_invariant_fallback_is_visible.py` |
| All model access goes through `llm.complete` | `tests/test_invariant_model_access.py` |
| No provider exception escapes as a 500 | `tests/test_failure_untyped_provider_error.py` |

Each invariant test was verified by breaking the code and watching that named test fail —
see `BUILD_LOG.md`. Tests run against a real Postgres. The datastore is never mocked; the
model always is.

```bash
make check-docker     # lint + mypy --strict + preflight + tests
```

## Known limitations

- The hypothesis is worthless — the model receives one sentence and no telemetry. Fixed at M3.
- Cost for hosted models is LiteLLM's price-table estimate, not a bill. Accurate to a few percent.
- No automatic retry on transient failures; the caller gets `503` + `Retry-After`. Retry
  belongs with durable execution at M6, not scattered through the handler.
- No authentication. Do not expose this to an untrusted network.
- Traces go to Jaeger, not Langfuse. See `OPEN_QUESTIONS.md` for why, and when that changes.
- Classification of "all fallbacks failed" is a message-matching heuristic, because
  LiteLLM discards the typed exception in that path. Documented in `llm.py`.
- A broken primary model is invisible from the HTTP status: the fallback absorbs it and
  the request still returns `200`. `fallback_used` and `make fallback-rate` are the
  signals. There is no alert on "primary is down" — that belongs with governance at M9.
- `SPEC.md` is missing one failure scenario (retry after model failure). A coding agent
  must not edit it; a human has to add the line.

## Where this is going

| | Milestone | Adds |
|---|---|---|
| M0 | Walking skeleton | this |
| M1 | The ruler | flagd + Chaos Mesh faults, SLO oracle, no-op / baseline arms, RCAEval RE2-OB / RE3-OB |
| M2 | Tools | MCP servers over Prometheus, Loki, Tempo, Kubernetes, git |
| M3 | One agent | LangGraph diagnosis graph, typed state, diagnosis baseline, Langfuse |
| M4 | Memory | Hybrid retrieval, service graph (state ledger deferred) |
| M5 | The swarm | Five parallel specialists, ranking, red herrings |
| M6 | Act and verify | Temporal owns control flow; audit log + injection suite first; RBAC-scoped idempotent writes |
| M7 | Console | Next.js incident view, streaming, approve/reject |
| M8 | Cloud | Terraform, EKS, Helm, ArgoCD, GitHub Actions |
| M9 | Governance and routing | OPA, redaction, LiteLLM proxy (referee deferred) |
| M10 | Proof | Live fault suite and RCAEval in CI, flake-tolerant regression gate |

Full plan: [`docs/PLAN.md`](docs/PLAN.md) (v2.1). v2 is kept at
[`docs/PLAN-v2.md`](docs/PLAN-v2.md); v1 at [`docs/PLAN-v1.md`](docs/PLAN-v1.md).
