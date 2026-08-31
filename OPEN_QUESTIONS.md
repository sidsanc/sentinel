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
