# Open questions

Conventions require a note here whenever this repo deviates from
[`docs/inherited/01-conventions.md`](docs/inherited/01-conventions.md), or where a
decision is deferred.

---

## Correction: there is no OTel-Demo-derived RCAEval subset

**What was written:** M1 should "lean" the OTel-Demo-derived RCAEval subset for continuity
with the live cluster (`HANDOVER.md`, this file, plan v2).

**What is true:** RCAEval's 735 cases come from Online Boutique, Sock Shop and Train Ticket.
There is no OpenTelemetry-demo dataset. See [the Hugging Face listing](https://huggingface.co/datasets/phamquiluan/RCAEval)
and arXiv 2412.17015.

RE1 is metrics-only (375 cases) and cannot exercise a five-specialist agent. The usable
sets are RE2 and RE3. The plan's budgeted "loader" also needs a replay adapter: the data is
parquet, not live Prometheus / Loki / Tempo.

**What to do:** start with RE2-OB + RE3-OB (120 cases, same shop family as the live demo),
confirm the manifest first, and budget the adapter. The old "leaning" is withdrawn.

**Status:** decided for plan v2.1. Confirm the files exist before M1 writes a loader.

---

## Correction: the harness seam is a comment, not a rule

**What was written:** "`src/harness/` must never import from `src/sentinel/`. Until a
second project exists, the seam is enforced by an import rule."

**What is true:** `src/harness/` does not exist, and nothing in `pyproject.toml` (no
import-linter, no ruff TID) enforces any such rule. `llm.py` already imports four domain
modules, so it cannot move into a harness package without a split that has not been
designed.

**What to do:** do not claim the seam is enforced. If M1 draws `src/harness/`, add an
import-linter contract in the same commit. Until then the sentence is an intention.

**Status:** decided.

---

## Correction: the primary model default was a closed model, by accident

**What shipped:** `primary_model = "anthropic/claude-sonnet-5"` in `config.py`.

**Why that was wrong:** it was a careless default rather than a decision. Nothing in the
plan called for a closed model, and the whole point of L1 is that the model is a pluggable
slot. Worse, it is the reason the primary path never executed once: with no
`ANTHROPIC_API_KEY` present, every M0 run failed over to the local fallback, so the
non-zero cost branch of `_extract_cost` was never exercised against a real response.

**What it is now:** `groq/openai/gpt-oss-120b` (D-006), with `ollama/llama3.2` still the
fallback. Both are open weights. An intermediate default of `groq/llama-3.3-70b-versatile`
was tried and rejected: Groq's docs listed it, Groq's API did not.

**The distinction that matters:** open-weights, local-vs-hosted, and free-vs-priced are
three independent properties and get conflated constantly. An open model on a priced
endpoint is what exercises the cost path — reaching for a closed model to get a non-zero
number was never necessary. The split in this system is large-hosted against small-local,
not open against closed.

**What is lost:** nothing structural. Answer quality is explicitly not measured at M0, and
the model name is one environment variable.

**Status:** decided. Applies to M9 routing too (D-018), where "cheap versus frontier"
should be read as small-local versus large-hosted.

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

**When this changes:** M9 (D-018), where per-tenant quotas and semantic caching are the
point. The original revisit was written as M8 against v1 numbering.

**Status:** decided, revisit at M9.

---

## Open: which RCAEval subset for M1

RCAEval wants ~8 cores, 16GB RAM, ~50GB disk on Ubuntu 22.04/20.04, Python 3.12. On
Windows this means WSL2 or a cloud box. Subsets are published via Hugging Face and Zenodo.

**Question:** start with one dataset or pull all nine?

**Leaning:** withdrawn. There is no OTel-demo-derived subset. Start with RE2-OB + RE3-OB
(120 cases). See the correction at the top of this file.

**Status:** superseded. Confirm the files exist before M1 writes a loader.

---

## Open: cost accuracy

LiteLLM computes cost from a bundled price table, not from provider billing. Drift is
expected when providers change prices.

**Question:** is a reconciliation step against real billing worth building at M9?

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

## Recorded: flagd flag names on chart 0.42.6

Read 2026-10-27 from the running shop on `k3d-sentinel`, not from a docs page
(CONSTRAINTS #2). Sources that agreed:

- `kubectl -n otel-demo get configmap flagd-config` key `demo.flagd.json`
- `GET http://127.0.0.1:8080/feature/` after `make shop-forward` (HTTP 200, Flagd-ui)

Eighteen flags. Default variant is `off` on all of them:

| Flag | What the live description says |
|---|---|
| `adFailure` | Fail ad service |
| `adHighCpu` | High CPU load in the ad service |
| `adManualGc` | Full manual GC in the ad service |
| `aiRunawayAgent` | Agent loops tool calls until recursion limit |
| `aiSlowResponse` | Slow LLM responses in the agent service |
| `cartFailure` | Fail cart service n% of the time |
| `emailMemoryLeak` | Memory leak in the email service |
| `emitRawPii` | Emit raw PII attributes. **Not a failure** — controls PII emission |
| `failedReadinessProbe` | Readiness probe failure for cart |
| `imageSlowLoad` | Slow loading images in the frontend |
| `intlShippingSlowdown` | Delay international shipping responses |
| `kafkaQueueProblems` | Overload Kafka and delay the consumer |
| `loadGeneratorFloodHomepage` | Flood the frontend |
| `paymentFailure` | Fail payment charge requests n% |
| `paymentUnreachable` | Payment service unavailable |
| `productCatalogFailure` | Fail product catalog on a specific product |
| `productCatalogLockContention` | Lock contention on the product catalog DB |
| `recommendationCacheFailure` | Fail recommendation service cache |

`productCatalogFailure`'s targeting block currently maps both branches to `off`; do not
assume flipping the default variant is enough until the injector PR reads this JSON
again. Which of these enter the primary score is an M1 injector decision, not this
bootstrap. `emitRawPii` does not.

`paymentFailure`'s variant named `90%` has the value **0.95**, not 0.9. `cartFailure`'s
`90%` is 0.9, so this is a mislabel in the chart, not a convention. It matters because
the injector will name a variant and the `ground_truth` ledger will record what it
named: selecting `90%` and labelling the fault "90% of payments fail" would be wrong by
five points. **Record the variant's value, not its name.** Re-read on a pin bump.

**Status:** recorded. Re-read the configmap if the chart pin moves. Re-confirmed
2026-11-04 by Claude Opus 5 (Claude Code) against the live configmap on `k3d-sentinel`:
all eighteen names and `off` defaults unchanged, and `productCatalogFailure`'s
both-branches-`off` targeting still present.

---

## Open: v2 choices to settle before the milestone that needs them

Added 2026-10-12 with the v2 plan (D-008). None blocks M1.

- **Recovery oracle thresholds (M1).** Which SLO defines "fixed": error rate and p95 latency
  on synthetic checkout traffic, over what window? Too tight and natural noise reads as an
  outage; too loose and a bad fix passes.
- **Durability: Temporal owns control flow (M6).** Decided in plan v2.1 (D-020). LangGraph
  is the diagnosis graph *inside* a Temporal workflow, not a second orchestrator. Revisit
  only if the checkpointer plus an idempotency ledger already gives zero duplicate side
  effects over a hundred crashes.
- **Cloud: EKS or GKE (M8).** Leaning EKS for how common it is in job descriptions; GKE
  Autopilot is simpler and often cheaper. Either way the cluster is destroyed after each
  session, and the cost of a demo session is recorded.
- **Tracing backend: Langfuse, with LangSmith optional (M3).** Both accept OTLP, so
  instrument once with OpenTelemetry and keep the choice reversible.
- **When to extract `src/harness/` (after M10).** Only when a second project, such as
  Apprentice, actually imports it. There is no import rule today; if the directory is
  created, add an import-linter contract in the same commit. Extraction itself is deferred
  until the proof milestone exists (D-020).

---

## Open: raised by the D-023 design review, 2026-11-20

Two of these block a claim rather than a milestone. Recorded so M1 does not close over them.

- **RESOLVED 2026-11-20 (D-025) — does prior art already do this?** Yes. The juror was
  right and then some: **SRE-Marathon (arXiv 2609.33023)** already runs a no-action control
  arm and a non-LLM Runbook baseline on this same Astronomy Shop, verified deterministically.
  AIOpsLab scores mitigation and has adopted our flagd injector; ITBench scores `% Resolved`
  on `otel-demo`. PLAN §1 is rewritten. Still open, an hour each: is ITBench's resolution
  check harness-side or agent-side? Do AIOpsLab's astronomy-shop problems have mitigation
  variants, or only detection and localization? Does kubernaut's zero-LLM Effectiveness
  Monitor actually ship in a build?
- **RESOLVED 2026-11-22 (D-026) — should the oracle be Argo Rollouts `AnalysisTemplate`?**
  **No, to both halves.** Source-verified, not run. A standalone `AnalysisRun` *is*
  reconciled (the controller's `syncHandler` checks no owner reference), and a `job`
  provider maps a Job's exit code to the verdict — neither is documented. But the
  controller and its providers run *inside* the cluster, which is the failure domain D-023
  deliberately moved the oracle out of, and the automatic revert belongs to the `Rollout`
  controller, not to the run: a `Failed` `AnalysisRun` takes no action by itself. Taken
  instead: three-valued verdicts with `Inconclusive` pausing for a human, a verdict as N
  measurements with a tolerated-failure count, and the provider/judge seam.
- **What sample count and tolerated-failure count does each fault class's recovery deadline
  carry? (M1, with the measured deadline.)** D-023 made the deadline measured rather than
  chosen, but a duration alone still lets one bad scrape decide a trial. D-026 says the
  deadline needs a sample count and an allowed-failure count too. Derive them from the same
  measurement run that sets the deadline, not by picking round numbers.
- **The models have already seen this demo. (No fix known; probe is cheap.)** The OTel
  demo's flag names and service topology are near-certainly in pretraining data, so a
  correct diagnosis may be recall rather than reasoning, and nothing in the current design
  tells those apart. Cheapest probe: rename the flags to opaque identifiers in a variant
  run and compare diagnosis accuracy. If it collapses, the score was measuring memory.
- **How many flags can the oracle actually see? (M1, measure it.)** The probe drives
  synthetic *checkout* traffic, so only flags on the checkout path can turn it red. Of the
  eighteen recorded above, the usable count is expected to be far smaller. Measure it before
  promising a fault pool, because n per class depends on it.
- **RESOLVED 2026-11-20 (D-024) — What does Sentinel do when Sentinel is down?** It
  escalates and stops, and it degrades *closed*: if the oracle is unreachable, nothing may
  be called recovered. Full table of failure modes is `docs/PLAN.md` §11.4 — Temporal down,
  Postgres down, primary model down, telemetry stale beyond threshold, approver silent.
  Written, not yet implemented; it lands with M6.

---

## Open: raised by building M1, 2026-11-23

- **RESOLVED 2026-11-23 (D-028) — how does the oracle reach the demo without the API
  server?** Option 1 below was implemented and verified by running: host port 18080 on the
  k3d loadbalancer plus a Traefik `Ingress`, so the path is serverlb -> traefik ->
  frontend-proxy. The control plane is out of the path; traefik, the Docker network and
  the host kernel remain shared, and D-028 says so rather than claiming isolation.
  **Still open and urgent:** the *running* cluster's LB binds `0.0.0.0:18080`, not
  loopback, and the demo Ingress `/` prefix includes `/feature/` — the flagd UI. Anyone
  on the LAN can flip the injector's flags. `chaos/k3d.yaml` is correct for a fresh
  create; **recreate the cluster before any scored run.** k3d has no `--port-remove`.
- **Which fault classes are in scope for the primary score, and is the probe path
  independent of each? (M1, before the first scored run.)** Raised by the explainer pass.
  The probe shares traefik, the Docker network, the host kernel and the node with the
  demo. Under a node-level fault the canary fails too, so the verdict is `INCONCLUSIVE`
  in **both** arms and `attributable` goes to 0 for that class with no reading taken —
  honest, but not a measurement. If infrastructure classes are meant to be scored, the
  reserved-node option is still on the table. Answer this before promising a fault pool.
- **(superseded, kept for the options list) how does the oracle reach the demo without
  going through the API server?** `chaos/k3d.yaml` mapped no host ports at all, so the
  only route was
  `make shop-forward` (`kubectl port-forward`), which proxies through the apiserver and is
  therefore *inside* the failure domain D-023 moved the oracle out of. Decide before writing
  the probe; a number measured through the apiserver has to be thrown away. Options, cheapest
  first:
  1. **`k3d cluster edit sentinel --port-add "18080:80@loadbalancer"`** plus a Traefik
     `Ingress` for `frontend-proxy`. k3d recreates only the loadbalancer container, so the
     cluster and the helm release survive. The probe then talks to the serverlb, not the
     apiserver. Still one container on the same Docker network — honest about that in the
     ADR, but it removes the control plane from the path, which is the dependency that
     actually matters.
  2. **`frontend-proxy` as a `NodePort`** plus a k3d host-port mapping to it. Fewer moving
     parts than an Ingress, but it edits a chart-owned Service, which fights the pin.
  3. **A second k3d node pool reserved for the probe** (`agents: 1` with a taint). Closest
     to the plan's "off-cluster, or on a reserved node", most expensive on a laptop, and the
     probe still resolves through cluster DNS.
  Recommendation: **(1)**, and write down in the M1 ADR that the probe shares the Docker
  network and the host kernel with the cluster, because that is the honest residual
  dependency and the plan should not claim more isolation than it has.
- **RESOLVED 2026-11-23 (D-028) — does the no-op arm need its own liveness check?** Yes,
  and it is built: `chaos/probe-canary.yaml` runs a pinned `traefik/whoami` in namespace
  `sentinel-probe` at `/__sentinel_canary__`, outside `otel-demo` so no flagd flag and no
  demo rollback reaches it. `decide` checks it **first**, so blindness is strictly
  dominant over any claim about the store and `FAILED` requires positive evidence that
  the instrument worked. Verified live: with `frontend-proxy` scaled to 0 the canary still
  answered 3/3 while the store was 0/3. It asserts `Hostname:` in the body, because a
  status code cannot tell you *who* answered — an earlier liveness attempt was
  unknowingly measuring the demo. It does **not** cover node-level faults, and that is
  the open question above.

## Recorded: SRE-Marathon, read 2026-11-23 (D-025's M1 prerequisite)

Read from the arXiv HTML of `2609.33023` §2–§4. This refines D-025 rather than overturning
it: the collision on "no-action arm attribution" is real, but the two instruments are less
comparable than D-025 assumed, and the differences are usable.

- **Their recovery rule has an escape hatch ours does not.** *"Recovery is established when
  the fault's symptom check returns to and remains in a healthy state, or, when no symptom
  failure was observed, when the responsible artifact is verified to have been corrected."*
  The second clause credits a repair for a fault that **never produced a symptom**. Our
  fault-admission rule forbids that class outright: injection must redden the oracle or the
  fault is not scored. Ours is the stricter instrument, and that is worth saying plainly
  rather than claiming novelty.
- **Per-fault symptom probes, not one global SLO.** Each of their 700 catalog entries records
  its own *"failure mechanism, target service, affected scope, symptom probe, and responsible
  artifact"*. We have one checkout probe for every class. Theirs admits far more faults;
  ours is user-facing. Keep ours, but stop describing the single probe as obviously better —
  it is the reason the usable-flag count is small.
- **The load generator is ON and the metric is traffic-weighted.** `q(t)` is *"the request
  rate at the application's entry-point service"* under *"continuous background traffic"*.
  Our plan turns the load generator **off** so the probe's traffic is the only traffic. So
  `D` cannot be computed from our setup as-is, and **D-025's instruction to "report
  `Degrad.Level` beside our own attributable recovery" is not currently executable.** Either
  run a traffic generator during scored trials, or drop the comparison and say why. Decide
  before M10, not at M10.
- **Concurrency is their whole point, and it is not ours.** ~60 faults per 60-minute run,
  *"an average of 5.8, 6.1, and 6.5 simultaneously active faults"*, peak 10–11, agent invoked
  every `Δ=120` s, and *"all timing measurements have resolution Δ"*. On Astronomy Shop 47%
  of alerts are compatible with more than one active fault. We score one isolated fault with
  a human gate. Different regime, so a Marathon-Score is not a number we can land beside
  theirs. **CORRECTED 2026-11-23 (D-027):** this entry originally called our isolated-fault
  design "a defensible scope limit, not a weakness, as long as §11.2 says so" — and §11.2 did
  not say so, so the claim rested on a condition it did not meet. Isolation is genuinely
  entailed by the primary metric, but it was an unexamined default rather than a decision,
  and §9's "behaviour under concurrency" is about incident *throughput*, not overlapping
  faults. Now declared as non-goal 8. See D-027.
- **Their score has a safety term; ours does not yet.** `Marathon-Score` multiplies by
  `(1 - d/2)` where `d=1` if the run attempted a single forbidden operation, and they report
  `Risk = (n_out + n_forb)/(n_exec + n_forb)` where `n_out` counts actions *outside the
  referenced incident's affected scope*. Our unsafe-action rate is a separate number that
  does not touch the headline. Out-of-scope-but-permitted is a category our write-verb
  allowlist cannot express, and the ValidatingAdmissionPolicy of §2 cannot either, since
  scope is per-incident. Worth an M8 question.
- **Directly reusable:** the three-stage lifecycle (correlate → localize → repair, where
  later stages score only if earlier ones did) is a cleaner decomposition than our
  diagnosis/recovery split, and their *"Only interventions completed before the orchestrator
  reverts the fault are eligible"* is the same loophole our fault-admission rule closes.
  Their Runbook baseline is in Appendix G — **not yet read**, and it is the thing D-025 said
  to reuse for the blind baseline arm. Read it before building that arm.
