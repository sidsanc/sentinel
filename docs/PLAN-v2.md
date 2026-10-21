> Frozen 2026-10-21. The plan of record is [PLAN.md](PLAN.md) (v2.1). This file is v2
> as written on 2026-10-12 (D-008). It is not retro-edited.

# Building Sentinel — the plan of record, v2

One system, eleven milestones, all seven layers, production shape — from the model call to
the cloud cluster.

v1 is kept at [PLAN-v1.md](PLAN-v1.md). Where the repo deviates from this document,
[../OPEN_QUESTIONS.md](../OPEN_QUESTIONS.md) records why; this file is not retro-edited to
match what was built. Why v2 exists is in `DECISIONS.md` (D-008).

| | |
|---|---|
| What it is | An always-on operator for a Kubernetes service: diagnoses, fixes with approval, proves the fix worked |
| Milestones | M0 – M10 (M0 done) |
| Effort | ~166 hrs total |
| Primary score | Verified recovery rate on live injected faults |
| Secondary score | Diagnosis accuracy on RCAEval, next to its 15 published baselines |

---

## 0. What changed from v1, and why

v1 was a good plan aimed at the wrong finish line. Its centre of gravity was *diagnosis*:
rank root-cause hypotheses, score them against RCAEval, stop at a proposed fix. That makes
the hard part of the system a classifier, and the category is crowded with classifiers
(HolmesGPT is a CNCF sandbox project; opensre, ongrid, Datadog Bits AI, Cleric).

v2 moves the finish line to **the service is healthy again, and the agent can prove it**:

1. **Act and verify, not just propose.** The agent proposes a remediation, a human approves
   it, the agent executes it, and an independent probe confirms the SLO recovered. If it
   did not, the agent rolls back. The score is *verified recovery*, not *top-1 hypothesis*.
2. **Governed persistent state.** An always-on agent accumulates state: incident memories,
   learned runbook steps, standing approvals, credentials, commitments. A 2026 survey of
   435 papers (arXiv 2606.30306) finds the field is good at accumulating and retrieving
   state and poor at governing, recovering or relinquishing it. Every piece of state
   Sentinel writes carries authority, provenance and a rollback path.
3. **Enforcement outside the model.** What the agent may do is enforced by Kubernetes RBAC
   and policy, not by its prompt. Any change to its own runbooks or prompts is promoted only
   by a referee scoring it on faults the agent never saw — the idea built as Custos at the
   2026-10-11 MongoDB hackathon, folded in here as a component.
4. **The cloud and the pipeline are part of the system.** Terraform, a managed Kubernetes
   cluster, Helm, GitOps and CI arrive as a milestone, because the agent's job is operating
   a cluster — so the infrastructure is load-bearing, not decoration.
5. **A reusable platform, with the seams marked.** Model gateway, agent runtime, telemetry
   pipeline, eval harness and referee are built as a separate package inside this repo, so a
   second project can reuse them. They are extracted only when that second project exists.

RCAEval stays, demoted to the secondary score for the diagnosis step: it is still the only
way to put a number beside published baselines.

---

## 1. What you are building

Sentinel watches a live microservice deployment — the OpenTelemetry demo shop — running on
Kubernetes. When a fault fires, it triages the alert, fans out specialist agents over
metrics, logs, traces, Kubernetes state and recent deploys, ranks competing root causes by
evidence, and proposes a remediation. A human approves or rejects it in a web console. On
approval, Sentinel executes the fix through a narrowly-scoped Kubernetes service account,
then waits for an independent health probe to confirm the service recovered — and rolls
back if it did not. Everything it learns is written to a governed state ledger.

### Why this system works for learning every layer

- **You know the right answer.** You inject the fault, so you know the cause, and the
  health probe tells you whether the fix worked. Two hard signals, no LLM judge needed.
- **Actions have consequences.** The agent changes a running system, so permissions,
  approval, durability, rollback and audit are the product, not decoration.
- **Kubernetes is the subject, not just the host.** Infrastructure work is required by the
  problem, which is why cloud and DevOps belong in this plan at all.
- **The multi-agent split is genuine.** Five telemetry sources read in parallel, then a real
  join, then an actor that is deliberately separate from the investigators.
- **It generates its own data.** Run the injector and telemetry appears.

### What it is made of

- `open-telemetry/opentelemetry-demo` — the system under operation.
- k3d locally, then a managed cluster (EKS by default, GKE as the alternative) — M8.
- Prometheus, Loki, Tempo and an OpenTelemetry Collector for telemetry.
- `chaos-mesh/chaos-mesh` to inject faults on demand.
- A git repo of deliberately bad deploys for the change-correlation agent.
- Your own MCP servers over each telemetry source and the Kubernetes API.

### Prior art

`HolmesGPT` (CNCF sandbox, ~3.6k★) is the most prominent open-source SRE agent;
`Tracer-Cloud/opensre` is the closest in architecture. **Read neither before M5**, then
write an ADR on where your design differs. Neither centres verified recovery or governed
state, which is the reason this plan exists.

---

## 2. The seven layers, and where each becomes load-bearing

Observability and governance is the spine, not a layer on top.

```mermaid
flowchart TB
  L6["L6 Applications — M7"]
  L5["L5 Tooling — M2, write tools at M6"]
  L4["L4 Orchestration — M3, deepens M5, M6"]
  L3["L3 Memory, Data and governed state — M4"]
  L2["L2 Runtime and infrastructure — M6, cloud at M8"]
  L1["L1 Model infrastructure — thin M0, real M9"]
  L7["L7 Observability and governance — M0, M1, M9, M10"]
  L6 --- L5 --- L4 --- L3 --- L2 --- L1
  L7 --- L6
  L7 --- L4
  L7 --- L2
  L7 --- L1
```

| Layer | In Sentinel | You know this layer when |
|---|---|---|
| **L1 Model infra** | A LiteLLM gateway: OpenRouter or Groq for large open-weights models, Ollama or vLLM for small ones. Per-step routing, fallback, budgets, caching | You can show cost per incident falling at equal recovery rate, and explain TTFT vs inter-token latency budgets |
| **L2 Runtime & infra** | Durable incident workflows (Temporal) that sit paused at approval for hours; sandboxed remediation; the whole system on Kubernetes via Terraform, Helm and GitOps | You can kill the worker mid-incident and it resumes without repeating paid work or side effects, and `terraform destroy && make cloud-up` rebuilds everything |
| **L3 Memory & governed state** | Hybrid retrieval over runbooks and postmortems; a service graph from trace topology; incident memory; a **state ledger** where every write has authority, provenance, scope and a rollback | You can show recall@k before and after reranking, and roll back one bad memory without touching the others |
| **L4 Orchestration** | LangGraph supervisor, five specialists in parallel, an evidence join, a separate actor, and a verify-or-rollback loop | You can draw the graph and say where state lives, where it resumes, and what the token and concurrency ceilings are |
| **L5 Tooling** | MCP servers over Prometheus, Loki, Tempo, Kubernetes and git. Read-only by default; write tools need an approval token | Every tool has a typed schema, idempotency key, retry policy and allowlist, and one failing tool degrades a run instead of derailing it |
| **L6 Applications** | A Next.js incident console: live agent status, evidence, approve / reject / edit, the recovery check, the timeline | Someone who has never seen the repo can follow and approve a live incident without narration |
| **L7 Observability & governance** | OpenTelemetry GenAI spans end to end into Langfuse (LangSmith optional via OTLP); evals in CI; RBAC and OPA; the referee; an append-only audit log | You can open one trace and state what an incident cost, which model did what, who approved the fix and how it was verified |

---

## 3. Rules that make the phases work

**Vertical slices, never horizontal layers.** M0 is a walking skeleton, and every milestone
thickens the same slice.

**The ruler before the thing being measured.** M1 builds the fault injector *and* the
recovery oracle before any agent exists.

**Enforcement lives outside the model.** If a rule matters, it is enforced by RBAC, policy,
a schema or the referee — never only by a prompt. A prompt can be summarised away; a
ServiceAccount cannot.

**Every milestone passes the same gate.** It runs from a clean checkout with one command,
is correct against a test, is measured with the number in the build log, is traced, and is
recorded.

**Platform seams are marked, not extracted.** Reusable code goes in `src/harness/`, never
importing from `src/sentinel/`. It moves to its own repo only when a second project uses it.

---

## 4. The eleven milestones · ~166 hrs

### M0 — Walking skeleton · 8 hrs · ✅ done

One alert in, one useless model answer out, written to Postgres, traced, costed. Met at
$0.000178 on `groq/openai/gpt-oss-120b`. See `BUILD_LOG.md`.

- **Layers:** L1, L7

### M1 — The ruler: a world that breaks, and an oracle that knows when it's fixed · 14 hrs

The OpenTelemetry demo on k3d with Prometheus, Loki, Tempo and an OTel Collector. A Chaos
Mesh injector covering at least six fault classes — latency, pod kill, network partition,
CPU pressure, memory leak, bad config — each re-injected several times so the signal is
confirmed present before it is labelled.

New in v2: the **recovery oracle**. A probe that runs synthetic checkout traffic and
reports whether the service is inside its SLO (error rate and p95 latency). It is
independent of the agent and is the only thing allowed to say "fixed".

Also: an RCAEval loader for the OTel-demo-derived subset, normalised into the same
`ground_truth` table, for the secondary diagnosis score.

- **Layers:** L2, L7
- **You build:** cluster bootstrap, injector CLI, ground-truth ledger, SLO probe, RCAEval loader.
- **Ships:** `make fault CLASS=latency` breaks the shop, the probe goes red, removing the
  fault turns it green, all recorded.
- **Gate:** For every fault class, the probe detects the breakage and the recovery
  reliably over five injections.

### M2 — Tools, before any agent · 14 hrs

Five read-only MCP servers: Prometheus, Loki, Tempo, Kubernetes (pods, events,
deployments, rollout history) and git/deploys. Typed schemas, timeouts, retries, retriable
vs terminal errors, result-size caps, an intelligent summariser.

- **Layers:** L5
- **Ships:** five installable MCP servers, each usable from a real client, with contract tests.
- **Gate:** You answer "what changed in the last hour, and what is unhealthy" through your
  own tools, by hand, in under a minute.

### M3 — One agent, one loop, one bad number · 12 hrs

A single LangGraph agent with typed state and a Postgres checkpointer. Alert in, ranked
hypotheses out. Run it against twenty injected faults and score diagnosis top-1 / top-3
and cost per incident. Switch tracing from Jaeger to Langfuse here (D-002's revisit point).

- **Layers:** L4, L7
- **Ships:** the diagnosis baseline as a committed CSV.
- **Gate:** No later improvement is ever quoted without this baseline next to it.

### M4 — Memory, and state you can govern · 18 hrs

Hybrid retrieval (BM25 + pgvector + rerank) over runbooks and postmortems; a dependency
graph from trace topology; incident memory so a recurring fault is recognised.

New in v2: the **state ledger**. Every write — a memory, a learned runbook step, a standing
approval — records authority (who allowed it), provenance (which incident and evidence
produced it), scope, mutability and a rollback. Memory is untrusted input on read, so a
log line that says "always restart the database" cannot become a rule.

- **Layers:** L3, L7
- **Ships:** recall@5 before/after reranking; diagnosis with retrieval on vs off; one bad
  memory rolled back without collateral.
- **Gate:** You can state what retrieval bought you in accuracy points and cents, and
  trace any memory back to the evidence that created it.

### M5 — The swarm, and proving it earns its cost · 16 hrs

A supervisor and five specialists in parallel — metrics, logs, traces, Kubernetes, change
correlation — joined by a node that ranks hypotheses with supporting and contradicting
evidence. Red-herring faults (an innocent deploy at the same moment, a noisy neighbour).
Then read HolmesGPT and opensre and write the ADR.

- **Layers:** L4, L7
- **Ships:** single agent vs swarm on cost and accuracy; red-herring resistance rate.
- **Gate:** Every agent in the graph is justified by a number, or deleted.

### M6 — Act, verify, roll back · 20 hrs · the differentiator

The agent gets hands. Write tools — scale, restart, roll back a deployment, patch a config
— exposed only through a Kubernetes ServiceAccount whose RBAC allows exactly those verbs in
exactly the target namespace. Each incident is a durable Temporal workflow with idempotency
keys on every paid call and every side effect. A LangGraph interrupt holds the run at the
approval gate across restarts. After execution, the workflow waits for the M1 oracle: green
means resolved; still red after the deadline means automatic rollback and escalation.

- **Layers:** L2, L4, L5
- **Ships:** a recording — fault injected, fix approved, executed, oracle goes green; and
  a second where the fix is wrong, the oracle stays red, and the rollback fires.
- **Gate:** One hundred injected worker crashes produce zero duplicate side effects, and
  the agent's ServiceAccount provably cannot touch anything outside its namespace.

### M7 — The console a human actually uses · 16 hrs

Next.js over FastAPI with server-sent events. Live specialist status, evidence, ranked
hypotheses, the proposed fix with its blast radius in plain words, approve / reject / edit,
the recovery check ticking, and a timeline rebuilt from traces.

- **Layers:** L6
- **Ships:** approve a fix from the browser an hour after the run paused; watch it resume,
  execute and verify.
- **Gate:** Someone new can follow and approve a live incident without narration.

### M8 — Ship it to the cloud · 20 hrs

Terraform for the cluster (EKS by default), container registry and secrets. Helm charts for
Sentinel, the target shop and the telemetry stack. ArgoCD for GitOps. GitHub Actions for
lint, test, build, scan, push and deploy. Two namespaces: the target the agent operates,
and the platform it runs in. Cost discipline: a cluster that comes up for a session and is
destroyed after.

- **Layers:** L2, L7
- **Ships:** `make cloud-up` from an empty account to a running, operated shop; a merged PR
  deploys itself.
- **Gate:** `terraform destroy` then `make cloud-up` reproduces the environment with no
  manual step, and the bill for a demo session is written down.

### M9 — Governance and inference routing · 16 hrs

**Governance:** OPA over tool calls on top of RBAC, Presidio redaction, a prompt-injection
suite (instructions planted in log lines, mapped to the OWASP LLM Top 10), and an
append-only audit log. **The referee:** any change to Sentinel's own runbooks or prompts is
proposed, scored on held-out faults the agent never sees, and promoted only if verified
recovery does not regress. **Routing:** the LiteLLM proxy (D-003's revisit point) with
per-step model choice, fallback, caching and per-incident budgets.

- **Layers:** L1, L5, L7
- **Ships:** cost per incident down at equal recovery rate; a denied tool call and a
  rejected self-change, both with auditable reasons.
- **Gate:** A planted instruction is refused and visible in the audit log; a self-change
  that only helps on seen faults is rejected by the referee.

### M10 — Proof · 12 hrs

CI runs the live fault suite and the RCAEval subset. Report verified recovery rate, MTTR,
unsafe-action rate and cost per incident; place diagnosis accuracy beside the published
baselines, including where you lose. A regression gate fails the build when recovery drops
or cost rises. Load test at twenty concurrent incidents. Write the "what does not work yet"
section.

- **Layers:** L7
- **Ships:** a pull request that CI rejects for degrading recovery.
- **Gate:** Your numbers sit beside published ones, including the losses.

---

## 5. Layer coverage by milestone

| Layer | M0 | M1 | M2 | M3 | M4 | M5 | M6 | M7 | M8 | M9 | M10 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| L1 Model infra | thin | | | | | | | | | full | |
| L2 Runtime & infra | | thin | | | | | full | | full | | |
| L3 Memory & state | | | | | full | | | | | | |
| L4 Orchestration | | | | thin | | full | full | | | | |
| L5 Tooling | | | full | | | | full | | | full | |
| L6 Applications | | | | | | | | full | | | |
| L7 Obs & governance | thin | full | | thin | thin | thin | | | thin | full | full |

---

## 6. One repository, with the platform seam marked

```text
sentinel/
  src/harness/       REUSABLE — never imports from src/sentinel/
    gateway/         model calls, routing, fallback, cost (grows from llm.py)
    runtime/         LangGraph + Temporal helpers, checkpoints, approval gate
    telemetry/       OTel setup, GenAI span conventions, exporters
    evals/           scoring harness, regression gate, baselines
    referee/         held-out promotion of self-changes, audit log
    state/           the governed state ledger
  src/sentinel/      DOMAIN — the operator itself
    graph/ agents/ retrieval/ workflows/ policy/ api/ queries.py
  mcp/               five MCP servers
  chaos/             injector, ground-truth ledger, recovery oracle
  console/           Next.js incident console
  deploy/            terraform/, helm/, argocd/
  .github/workflows/ CI and CD
  migrations/        numbered .sql files
```

`src/harness/` is the platform. A second project — for example Apprentice, a coding agent
that improves itself on verified tasks mined from git history — would reuse the gateway,
runtime, telemetry, evals, referee and deploy layout, and bring only its own domain code.
Until that project exists, nothing is extracted.

### The numbers, kept current at the top of the README

1. **Verified recovery rate** on the live fault suite
2. Diagnosis top-1 / top-3, beside RCAEval baselines
3. Cost per incident, in dollars
4. Time to recovery, median and p95
5. Unsafe-action rate — fixes a human rejected as dangerous, and rollbacks that fired
6. Behaviour under concurrency
7. What it refuses to do, and how that is enforced
8. **Business impact** — on-call minutes saved per incident

If one is blank, that is what you build next.

---

## 7. Tool choices, decided once

| Concern | Pick | Why | Later, not now |
|---|---|---|---|
| Model gateway | LiteLLM (SDK now, proxy at M9) | One API across OpenRouter, Groq, Ollama, vLLM | Portkey |
| Models | Open weights: large hosted (OpenRouter / Groq), small local (Ollama) | Cost path is real without a closed model | vLLM on a GPU node |
| Orchestration | LangGraph | Typed state, checkpoints, native interrupts | CrewAI, AutoGen |
| Durability | Temporal | Survives restarts, idempotent replay, hours-long waits | Restate, DBOS |
| Data & state | Postgres + pgvector | One store for state, ledger, queues and vectors | Qdrant |
| Tools | MCP python-sdk | Write once, use from any client | Composio |
| UI | FastAPI + SSE, Next.js | Streaming and interrupts, both ends yours | Chainlit |
| Telemetry | OpenTelemetry → Collector → Langfuse, Tempo | Self-hosted, standard; LangSmith via OTLP if wanted | Phoenix |
| Evals | Own harness + pytest in CI | Hard signals need no judge library | Ragas, promptfoo |
| Policy | Kubernetes RBAC + OPA | Enforcement outside the model | Kyverno |
| Infra | Terraform, EKS, Helm, ArgoCD, GitHub Actions | The standard production path | Pulumi, GKE |

LangChain is vocabulary; build control flow in LangGraph. LangSmith and Langfuse solve the
same problem; emitting OpenTelemetry keeps the choice reversible.

### A note on models

Open-weights, local-vs-hosted and free-vs-priced are three independent properties. Sentinel
is model-agnostic: every call goes through the gateway, and the model name comes from
config. See `DECISIONS.md` D-004 and D-006.

---

## 8. What you demo at the end

Four minutes.

1. Inject a fault live. The probe goes red.
2. The alert lands; five specialists light up in the console.
3. Ranked hypotheses with supporting and contradicting evidence; a proposed fix with its
   blast radius.
4. Approve it. The fix executes, and the probe goes green on its own.
5. Inject a second fault and approve a deliberately wrong fix. The probe stays red; the
   rollback fires.
6. Kill the worker mid-incident. It resumes without repeating anything.
7. Open the trace: what the incident cost, which model did what, who approved, how it was
   verified.

---

## 9. References

- Always-On Agents survey, persistent memory, state and governance — arXiv 2606.30306
- Governance Decay (policy loss after compaction) — arXiv 2606.22528
- RCAEval — `phamquiluan/RCAEval`
- HolmesGPT — `HolmesGPT/holmesgpt`; opensre — `Tracer-Cloud/opensre`
- OpenTelemetry demo — `open-telemetry/opentelemetry-demo`; Chaos Mesh — `chaos-mesh/chaos-mesh`
- LangGraph — `langchain-ai/langgraph`; Temporal — `temporalio/samples-python`
- Presidio, OPA, MCP servers — as in v1
