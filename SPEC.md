# SPEC — M0, the walking skeleton

Source of truth. Never edited by a coding agent.

## Goal

Prove the pipeline end to end with no intelligence in it. One alert enters, is stored,
produces exactly one model call, and the call's cost is recorded and readable.

Success is not answer quality. Success is that every layer is connected and observable.

## Scope

In scope: HTTP intake, validation, persistence, one model call with fallback, cost
capture, tracing, migrations, tests.

Out of scope, deliberately: agents, tools, retrieval, memory, retry, durability, auth,
any user interface.

## Invariants

1. **An alert is persisted before the model is called.** If every downstream step fails,
   the alert row still exists. Alerts are never lost to a provider outage.
2. **Delivery is idempotent on `run_id`.** Delivering the same alert N times produces one
   alert row, one investigation row, and one model call.
3. **Every model call records an integer cost in microdollars**, and the total for a run
   is readable in one query.
4. **All model access goes through `llm.complete`.** No provider SDK is imported outside
   `llm.py`.
5. **Every model call is bounded** by both `max_tokens` and a timeout.

## Failure scenarios that must be handled

| Scenario | Required behaviour |
|---|---|
| Primary model unavailable | Fall back to secondary; response names the model that answered |
| Both models unavailable, transient | `503` + `Retry-After`; alert still stored |
| Model rejects the request permanently | `502`; alert still stored |
| Same alert delivered twice | Second returns `deduplicated: true`, no new cost |
| Database unreachable at startup | Startup fails loudly, not silently |

## The gate

Point at a trace and state that request's cost in dollars.

## Interface

```
POST /alerts        -> AlertOut   (creates or deduplicates)
GET  /alerts/{id}   -> [InvestigationOut]
GET  /health        -> {"status": "ok"}
```

## Explicit non-goals

Answer quality is not measured at M0 and must not be optimised here. The prompt is
deliberately weak so that the absence of real telemetry is visible rather than disguised.
