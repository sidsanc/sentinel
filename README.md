# Sentinel

An agentic incident commander. When something breaks in production, an on-call engineer
pieces the cause together from four places — metrics, logs, traces, recent deploys —
usually under time pressure. That first investigation is slow and largely mechanical.
Sentinel does it automatically and hands back ranked causes with evidence, and it cannot
touch production without a human approving.

**Status: M0 of 10 — the walking skeleton.** There is no intelligence yet, by design.
New here? Read [`docs/EXPLAIN-M0.md`](docs/EXPLAIN-M0.md), which explains every part of
this from first principles.

## What works today

One alert in, one hypothesis out, fully wired end to end:

```mermaid
flowchart LR
    A[POST /alerts] --> B[validate<br/>AlertIn]
    B --> C[(store alert<br/>idempotent on run_id)]
    C -->|new| D[ask model<br/>llm.complete]
    C -->|duplicate| G[return existing]
    D --> E[(record attempt<br/>+ cost)]
    E --> F[sum run cost]
    F --> G[respond]
    D -.span.-> T[Jaeger]
    A -.span.-> T
```

## Quickstart

```bash
cp .env.example .env          # add a real GROQ_API_KEY (optional — see below)
make up                       # Postgres + Jaeger + API + migrations
make smoke                    # send one alert
make trace                    # trace UI at :16686
```

Without any API key it still runs, provided `ollama pull llama3.2` has been done: the
primary model fails and the fallback answers. That is worth watching once — check
`gen_ai.response.model` on the `llm.complete` span and you will see it say `ollama/...`
when you asked for Groq. Most people never see their failover actually fire.

Both models are open weights. The split is large-hosted against small-local, not open
against closed — an open model on a priced endpoint is what makes the cost path real.
Swapping either is an environment variable, never a code change.

Tests run in the container against the compose Postgres:

```bash
make test-docker
```

`make test` runs them on the host with a throwaway Postgres via testcontainers. On
Windows machines where Application Control blocks unsigned native DLLs, LiteLLM cannot
import on the host at all — use `make test-docker` there.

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
| Duplicate delivery yields one incident and one model call | `tests/test_invariant_delivery_is_idempotent.py` |
| Every call records integer cost; run totals sum | `tests/test_invariant_cost_is_recorded.py` |
| No provider exception escapes as a 500 | `tests/test_failure_untyped_provider_error.py` |

Each was verified by breaking the code and watching the test fail — see `BUILD_LOG.md`.
Tests run against a real Postgres via testcontainers. The datastore is never mocked; the
model always is.

```bash
make check     # lint + mypy --strict + tests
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
- A broken primary model is invisible from the outside: the fallback absorbs it and the
  request still returns `200`. Only the `model` field in the response reveals it. There is
  no alert on "primary is down" — that belongs with the governance layer at M8.

## Where this is going

| | Milestone | Adds |
|---|---|---|
| M0 | Walking skeleton | ✅ this |
| M1 | Ground truth | RCAEval benchmark + Chaos Mesh injector |
| M2 | Tools | MCP servers over Prometheus, Loki, Tempo, git |
| M3 | One agent | LangGraph, typed state, first accuracy baseline |
| M4 | Retrieval | Hybrid search, dependency graph, incident memory |
| M5 | The swarm | Four parallel specialists, ranking, red herrings |
| M6 | Durability | Temporal, idempotency ledger, human approval gate |
| M7 | Console | Next.js incident view, streaming, approve/reject |
| M8 | Governance | OPA, redaction, injection defence, model routing |
| M9 | Proof | Score against published baselines, CI regression gate |

Full plan: https://claude.ai/code/artifact/ce661b32-602a-46bd-98d7-b0c1caf3ffd9
