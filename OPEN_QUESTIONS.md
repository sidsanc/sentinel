# Open questions

Conventions require a note here whenever this repo deviates from
`agentic-program/docs/01-conventions.md`, or where a decision is deferred.

---

## Correction: the primary model default was a closed model, by accident

**What shipped:** `primary_model = "anthropic/claude-sonnet-5"` in `config.py`.

**Why that was wrong:** it was a careless default rather than a decision. Nothing in the
plan called for a closed model, and the whole point of L1 is that the model is a pluggable
slot. Worse, it is the reason the primary path never executed once: with no
`ANTHROPIC_API_KEY` present, every M0 run failed over to the local fallback, so the
non-zero cost branch of `_extract_cost` was never exercised against a real response.

**What it is now:** `groq/llama-3.3-70b-versatile`, with `ollama/llama3.2` still the
fallback. Both are open weights.

**The distinction that matters:** open-weights, local-vs-hosted, and free-vs-priced are
three independent properties and get conflated constantly. An open model on a priced
endpoint is what exercises the cost path — reaching for a closed model to get a non-zero
number was never necessary. The split in this system is large-hosted against small-local,
not open against closed.

**What is lost:** nothing structural. Answer quality is explicitly not measured at M0, and
the model name is one environment variable.

**Status:** decided. Applies to M8 routing too, where "cheap versus frontier" should be
read as small-local versus large-hosted.

---

## Deviation: Jaeger at M0, not Langfuse

**Convention/plan said:** traces to Langfuse from M0.

**What was built:** OpenTelemetry → Jaeger (one container).

**Why:** self-hosting Langfuse v3 needs Postgres *plus* ClickHouse, Redis and MinIO — four
extra services before a single line of agent code exists. That is a lot of surface for a
milestone whose entire purpose is proving the pipeline connects. Jaeger is one container,
speaks OTLP natively, and shows the waterfall.

**What is lost:** Langfuse's LLM-specific views — prompt/completion inspection, cost
dashboards, dataset and eval integration. Cost is captured in Postgres regardless, so the
M0 gate is unaffected.

**When this changes:** M3, when there is a real agent loop and prompt-level inspection
starts paying for itself. The instrumentation is standard OTel, so this is an exporter
change, not a rewrite.

**Status:** decided, revisit at M3.

---

## Deviation: LiteLLM SDK, not the LiteLLM proxy

**Convention/plan said:** "LiteLLM in front of one hosted and one local model."

**What was built:** the LiteLLM Python SDK with a fallback list, in-process.

**Why:** the proxy is a separate service to run and configure. The SDK gives the same
routing and fallback behaviour for M0 with one fewer moving part.

**What is lost:** central spend caps per API key, and a shared cache across processes.

**When this changes:** M8, where per-tenant quotas and semantic caching are the point.

**Status:** decided, revisit at M8.

---

## Open: which RCAEval subset for M1

RCAEval wants ~8 cores, 16GB RAM, ~50GB disk on Ubuntu 22.04/20.04, Python 3.12. On
Windows this means WSL2 or a cloud box. Subsets are published via Hugging Face and Zenodo.

**Question:** start with one dataset (probably the OTel-Demo-derived one, for continuity
with the live cluster) or pull all nine?

**Leaning:** one dataset. Nine is a disk and patience problem before it is a learning one.

**Status:** open, decide at the start of M1.

---

## Open: cost accuracy

LiteLLM computes cost from a bundled price table, not from provider billing. Drift is
expected when providers change prices.

**Question:** is a reconciliation step against real billing worth building at M8?

**Status:** open, low priority. Note the estimate in the README rather than implying it
is a bill.

---

## Deferred: four collaboration documents, with triggers

Adopted 2026-08-30: `HANDOVER.md`, `DECISIONS.md`, `CONSTRAINTS.md`, `ROLLBACK.md`.
The AI Collaboration Field Guide proposes nine. The rest are deferred deliberately, each
with a trigger — adopting all nine now would repeat the failure that made
`agentic-program/` unreadable.

| Deferred | Trigger | Why not now |
|---|---|---|
| `FLOW.md` | **M3** | `docs/EXPLAIN-M0.md` §3 already traces one request end to end. When the LangGraph state machine lands, a linear walkthrough stops being sufficient. |
| `BUG.md` / `FEATURE.md` | When `BUILD_LOG.md` stops scaling | At one entry per milestone the log is still readable. Split when finding a past failure needs search rather than scrolling. |
| `ARCHITECTURE.md` | **Never — rejected** | `README.md` and `docs/PLAN.md` cover it. A third copy would drift out of sync with both. |
| OpenLLMetry | **M3** | We hand-roll `gen_ai.*` attributes correctly today (`docs/otel-version.md`). It is another dependency; evaluate when the agent loop makes richer instrumentation worth it. |

**Status:** decided. Revisit each at its trigger, not before.

---

## Open: what "business impact" measures for Sentinel

The seventh number (`docs/PLAN.md` §6) is defined but not yet measurable.

Candidates: on-call minutes saved per incident; share of incidents where the top-ranked
hypothesis was accepted; reduction in time-to-hypothesis versus an unaided baseline.

The honest difficulty: with a single user and injected faults, any of these is a
self-reported estimate rather than a measurement. The least dishonest version is probably
**time-to-first-ranked-hypothesis against a human baseline on the same injected fault** —
you can actually time yourself doing it manually.

**Status:** open. Decide at M5, when there is a ranking worth timing.

---

## Open: v2 choices to settle before the milestone that needs them

Added 2026-10-12 with the v2 plan (D-008). None blocks M1.

- **Recovery oracle thresholds (M1).** Which SLO defines "fixed": error rate and p95 latency
  on synthetic checkout traffic, over what window? Too tight and natural noise reads as an
  outage; too loose and a bad fix passes.
- **Durability: Temporal or LangGraph's checkpointer alone (M6).** Temporal is the plan.
  Revisit only if the checkpointer plus an idempotency ledger already gives zero duplicate
  side effects over a hundred crashes.
- **Cloud: EKS or GKE (M8).** Leaning EKS for how common it is in job descriptions; GKE
  Autopilot is simpler and often cheaper. Either way the cluster is destroyed after each
  session, and the cost of a demo session is recorded.
- **Tracing backend: Langfuse, with LangSmith optional (M3).** Both accept OTLP, so
  instrument once with OpenTelemetry and keep the choice reversible.
- **When to extract `src/harness/` (after M10).** Only when a second project, such as
  Apprentice, actually imports it. Until then the seam is enforced by an import rule.
