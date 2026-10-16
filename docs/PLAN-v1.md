# Building Sentinel — plan of record, v1 (superseded by PLAN.md, v2, on 2026-10-12)

One system, ten milestones, all seven layers, production shape.

Transcribed from the Claude artifact. The rendered export is kept alongside at
[building-sentinel.html](building-sentinel.html); this file is the greppable copy and the
one to edit. Where the repo has already deviated, [../OPEN_QUESTIONS.md](../OPEN_QUESTIONS.md)
records why — this document is not retro-edited to match what was built.

| | |
|---|---|
| What it is | Agentic incident commander |
| Milestones | M0 – M9 |
| Effort | ~142 hrs total |
| Scored against | RCAEval, 735 real cases |

---

## 1. What you are building

Sentinel watches a live microservice deployment. When something breaks, it triages the
alert, fans out to specialist agents that read metrics, logs, traces and recent code changes
in parallel, forms competing root-cause hypotheses ranked by evidence, and proposes a
remediation it is **never permitted to execute** without a human approving it.

### Why this system and not a chatbot

- **You know the right answer.** You inject the fault, so you have ground truth. Every
  milestone can be scored against it. This is the single most important property, and
  almost no portfolio project has it.
- **It generates its own data.** No dataset to license, scrape or clean. Run the chaos
  injector and telemetry appears.
- **Every layer is load-bearing.** The agent touches production, so approval gates and
  audit logs are the product, not decoration bolted on at the end.
- **The multi-agent part is genuine.** Four specialists reading four different telemetry
  sources in parallel, then a real join and ranking step — not one prompt called in a loop
  with role names attached.

### What it is made of, all open source

- `open-telemetry/opentelemetry-demo` — a realistic polyglot microservice shop that emits
  genuine traces, metrics and logs.
- k3d for a local cluster; Prometheus, Loki and Tempo as the telemetry backends.
- `chaos-mesh/chaos-mesh` to inject latency, pod kills, network partitions and CPU
  pressure on demand.
- A git repo of deliberately bad deploys, so the change-correlation agent has something
  true to find.
- Your own MCP servers over each telemetry source — the part you will reuse in every
  future project.

### Prior art — read this before you build

This category already exists and you should know that going in. `Tracer-Cloud/opensre` is
an Apache-2.0 AI-SRE framework doing much the same shape — alert ingest, context assembly,
hypothesis framing, parallel investigation, hypothesis evaluation — with 60+ integrations
and scored synthetic RCA suites. It is public alpha. `swapnildahiphale/OpenSRE` is a
separate memory-first take built around episodic memory and a knowledge graph. Commercial
products exist too.

This is an advantage, not a problem. You are building to learn, and having a real
implementation to compare your architecture against is worth more than an empty field where
you never find out whether your design was reasonable. **The instruction is: do not read
them before M5**, then read them carefully and write an ADR on where your graph differs and
which choice was better. Do not fork either one — you would skip every layer this plan
exists to teach.

### How this replaces the other two plans

The fifteen-project program in `agentic-program/` teaches the same layers by building
fifteen disconnected things, which is why it reads as confusing: nothing composes, so
nothing sticks. This is the same material as one system, where each milestone visibly
depends on the last. Two pieces of that program are still worth keeping and are folded in
below — the durable task store idea lands in M6, and its five definition-of-done gates
become the milestone gate used throughout. `Leap10X/` is a different domain but the same
architecture; if you would rather keep it as the vehicle, this milestone spine maps onto it
directly, because the milestones are shaped by layer, not by domain.

---

## 2. The seven layers, and where each one arrives

The original list had six. The seventh — the one most roadmaps drop and most production
systems live or die on — is **Memory, Data & Retrieval**. It sits between the runtime and
orchestration: what the agent knows, how it recalls, and how facts get in.

Note the structure. Observability and governance is **not a layer stacked on top**; it is a
spine touching every other layer. Draw it that way in your own architecture diagrams and
you will already be ahead of most candidates.

```mermaid
flowchart TB
  L6["L6 Applications — M7"]
  L5["L5 Tooling and Enrichment — M2"]
  L4["L4 Orchestration — M3, deepens M5"]
  L3["L3 Memory, Data and Retrieval — M4"]
  L2["L2 Agent Runtime and Infrastructure — M6"]
  L1["L1 Foundation Model Infrastructure — thin M0, real M8"]
  L7["L7 Observability and Governance — M0, M8, M9"]
  L6 --- L5 --- L4 --- L3 --- L2 --- L1
  L7 --- L6
  L7 --- L4
  L7 --- L2
  L7 --- L1
```

### L6 — Applications · arrives M7

The surface a human touches. Streaming, interruption, approval, and the ability to watch
what the agent is doing mid-run.

*In Sentinel:* an incident console showing live agent status, the evidence each specialist
found, ranked hypotheses, and the approve / reject / edit control.

**You know this layer when** the UI streams tokens and tool-call status, and a user can
interrupt a run and resume it.

### L5 — Tooling & Enrichment · arrives M2

The hands of the agent. Typed tool schemas, MCP servers, retries, timeouts, allowlists.
Most agent failures are tool failures wearing a costume.

*In Sentinel:* MCP servers over Prometheus, Loki, Tempo, Kubernetes and git. Read-only by
default; write tools exist but demand an approval token.

**You know this layer when** every tool has a typed schema, an idempotency key, a retry
policy and an allowlist — and one failing tool degrades the run instead of derailing it.

### L4 — Orchestration · arrives M3, deepens M5

Control flow across agents: graphs, supervisors, shared state, parallel fan-out, human
interrupts, termination conditions.

*In Sentinel:* a supervisor fanning out to four specialists, a join that ranks competing
hypotheses by supporting and contradicting evidence, and a conditional verify loop.

**You know this layer when** you can draw your graph and say exactly where state lives,
where it can resume, and what the token and concurrency ceilings are.

### L3 — Memory, Data & Retrieval · arrives M4 · the missing one

Parsing, chunking, embedding, hybrid search, reranking, graphs — plus agent memory: what
gets written, what decays, what gets consolidated.

*In Sentinel:* runbooks and past postmortems in hybrid retrieval, a service-dependency
graph for blast-radius reasoning, and incident memory so a recurring fault is recognised on
sight.

**You know this layer when** you have a retrieval eval set and can show recall@k before and
after reranking, with the number written down.

### L2 — Agent Runtime & Infrastructure · arrives M6

Where agent code and its tool calls actually execute. Sandboxing, durability, retries,
concurrency. The layer that separates a demo from a service.

*In Sentinel:* each incident is a durable workflow that survives restarts and can sit paused
at the approval gate for hours. Remediation scripts execute sandboxed.

**You know this layer when** you can kill the process mid-run and the agent resumes from its
last checkpoint without repeating paid work.

### L1 — Foundation Model Infrastructure · thin at M0, real at M8

Serving, routing, caching, quotas. Where latency and cost are actually won or lost.

*In Sentinel:* a small local model triages and classifies; a larger model is called only for
synthesis and postmortems. You measure the cost delta at equal accuracy. Both are open
weights — the split is small-local versus large-hosted, **not** open versus closed. See
[A note on models](#a-note-on-models).

**You know this layer when** you can explain KV cache, continuous batching, and why
time-to-first-token and inter-token latency need separate budgets.

### L7 — Observability & Governance · the spine · M0, M8, M9

Not a layer on top. It touches every other layer, from the first milestone onward.

---

## 3. Three rules that make the phases work

**Vertical slices, never horizontal layers.** M0 is a walking skeleton: one alert enters,
one useless answer comes out, and the whole pipeline is wired end to end. Every later
milestone thickens that slice. If you build bottom-up layer by layer, you will have four
layers and nothing that runs — which is precisely what makes a fifteen-project plan
collapse.

**Ground truth arrives before intelligence.** M1 builds the fault injector before any agent
exists. You cannot improve what you cannot score, and every milestone from M3 onward is
judged against the fault you injected. Build the ruler before the thing being measured.

**Every milestone passes the same gate.** It runs from a clean checkout with one command.
It is correct against a test. It is measured, with the number written into the build log.
It is traced, so you can see where the time and money went. It is recorded — one entry
saying what you tried, what broke, what you chose. No milestone is done until all five hold.

---

## 4. The ten milestones · ~142 hrs

Each one ends with something that runs and a number in the build log. The numbers matter
more than the code: they are what turns "I built an agent" into "I built an agent that
resolves 62% of injected faults for 11 cents each, and here is where it fails."

### M0 — Walking skeleton · 8 hrs

No agents. No intelligence. One alert arrives at a FastAPI endpoint, gets written to
Postgres, triggers exactly one model call through LiteLLM that returns something useless,
and emits one trace to Langfuse. The entire pipeline exists end to end and is wired
together, badly.

This milestone feels like a waste of time and is the reason the other nine work. You are
proving the plumbing before there is anything interesting to debug on top of it.

- **Layers:** L1, L7
- **You build:** Docker Compose with Postgres and Langfuse. A FastAPI service with one
  endpoint. LiteLLM in front of one hosted and one local model. OpenTelemetry wired to
  Langfuse. A Makefile.
- **Ships:** `make up` on a clean checkout, then one POST produces one row and one complete
  trace.
- **Gate:** You can point at the trace and state the cost of that single request in dollars.

### M1 — The ruler: a published benchmark, plus a world that breaks on command · 12 hrs

Two halves, and the order matters. First, adopt a benchmark. Pull RCAEval — nine datasets,
735 real failure cases across eleven fault types, with fifteen reproducible baselines
already published. Normalise its ground truth into one internal table: fault category,
root-cause entity, causal propagation chain, evidence checkpoints.

Then build the live world. The OpenTelemetry demo on k3d with Prometheus, Loki and Tempo,
plus a Chaos Mesh injector. This is no longer where your score comes from — it is the live
demo, and the source of fault classes the benchmark does not cover.

This is the correction that matters most in the plan. Hand-rolling twenty labelled faults
gives you a number only you believe. Scoring against RCAEval gives you a number you can put
next to published baselines, which is a categorically stronger claim and costs less work.
Keep the injector anyway: replaying a dataset teaches you nothing about running a system.

One discipline borrowed from the literature: any fault you label yourself is only admitted
to the eval set after you have injected it several times and confirmed the signal is
genuinely present in the telemetry. **Label what an engineer could actually observe, not
what your injection command intended.**

- **Layers:** L2, L7
- **You build:** An RCAEval loader normalising its schema into your `ground_truth` table; a
  local cluster with three telemetry backends; and a Chaos Mesh injector covering at least
  six classes — latency, pod kill, network partition, CPU pressure, memory leak, bad config
  — with the re-injection check above.
- **Ships:** Two commands — replay a benchmark case offline with no cluster running, and
  inject the same fault class live.
- **Gate:** You can score against a published dataset and reproduce a live fault on demand.

### M2 — Tools, before any agent exists · 14 hrs

Four MCP servers — Prometheus, Loki, Tempo, and git/deploys. Typed schemas, timeouts,
retries with backoff, structured errors that distinguish retriable from terminal, and hard
result-size caps so a query cannot blow the context window. Every tool is read-only.

Test each one standalone by connecting it to Claude Code and asking real questions about
your cluster. If a tool is awkward for you to use by hand, it will be worse for an agent.

- **Layers:** L5
- **You build:** MCP servers with PromQL, LogQL and TraceQL query tools; a git tool
  returning commits and deploys in a time window; a result summariser that truncates
  intelligently rather than by character count.
- **Ships:** Four installable MCP servers, each usable from a real client, with a contract
  test per tool.
- **Gate:** You answer "what changed in the last hour" through your own tooling, by hand, in
  under a minute.

### M3 — One agent, one loop, one bad number · 12 hrs

A single triage agent on LangGraph with typed state and a checkpointer. It receives an
alert, calls the M2 tools in whatever order it likes, and emits a ranked list of root-cause
hypotheses. Then you run it against twenty injected faults and score it.

It will do poorly — expect somewhere around a third of faults identified. **That number is
the most valuable artifact of the milestone.** Everything after this is measured as a delta
against it.

- **Layers:** L4, L7
- **You build:** A typed LangGraph state machine, a Postgres checkpointer, a scoring harness
  that compares the top hypothesis against the ground-truth ledger, and a per-run cost
  record.
- **Ships:** Your baseline — top-1 and top-3 hypothesis accuracy over twenty faults, plus
  cost per incident.
- **Gate:** The baseline is committed as a CSV. You never quote a later improvement without
  it.

### M4 — Give it something to know · 16 hrs

Runbooks and past postmortems behind hybrid retrieval — BM25 plus vector, then a reranking
pass. A service dependency graph so the agent can reason about blast radius. Incident
memory, so the second occurrence of a fault is recognised rather than re-derived from
scratch.

Build the retrieval eval set first: thirty questions with known-correct source documents.
Measure recall@5 before and after reranking. If it moves less than fifteen points, your
chunking is wrong, not your reranker.

- **Layers:** L3, L7
- **You build:** pgvector plus BM25 hybrid retrieval, a reranker, a dependency graph built
  from Tempo trace topology, and an incident-memory table with a write policy and a decay
  rule.
- **Ships:** A recall@5 before/after table, and hypothesis accuracy with retrieval on versus
  off.
- **Gate:** You can state what retrieval bought you in accuracy points and in cents per
  incident.

### M5 — The swarm, and proving it earns its cost · 18 hrs

Split the single agent into a supervisor and four specialists — metrics, logs, traces,
change correlation — running in parallel. A join node collects their findings and ranks
competing hypotheses with explicit supporting and contradicting evidence for each.

Then do the part nobody does: run the swarm and the M3 single agent on the same benchmark
split and compare accuracy and cost. **If the swarm is not meaningfully better, say so in
the README and explain why.** That honesty is worth more than a flattering number.

Add adversarial red herrings. Inject a correlated-but-innocent signal alongside the real
fault — a deploy that happened at the same time and changed nothing, a noisy neighbour
spiking CPU on an unrelated node. Score whether the ranking is fooled. This tests the join
node far more sharply than accuracy alone, and it is exactly what the existing open-source
SRE agents grade themselves on.

- **Layers:** L4, L7
- **You build:** Parallel fan-out with per-branch token ceilings, a join with structured
  evidence, hypothesis ranking, a red-herring injector, and a comparison harness against the
  M3 baseline.
- **Ships:** A cost-versus-quality curve — single agent against swarm — plus a red-herring
  resistance rate.
- **Gate:** You can justify every agent in the graph, or you have deleted it.

### M6 — Durability and the human gate · 18 hrs · the differentiator

Each incident becomes a durable workflow under Temporal. Checkpoint after every node.
Idempotency keys on every paid call, so a replay never re-bills. A LangGraph interrupt at
the approval gate that persists — the run can sit paused for hours across a server restart
and resume exactly where it stopped.

This is the milestone that separates you from everyone with an agent demo. Almost nobody
building agents can talk about durable execution, and almost everybody hiring for production
agents cares about it. Record a terminal session of the crash test.

- **Layers:** L2, L4
- **You build:** Temporal workflows and activities, an idempotency ledger keyed on tool call
  plus arguments, a durable approval gate, and a sandboxed executor for any remediation
  script.
- **Ships:** A recording — run starts, worker killed mid-flight, worker restarts, run
  resumes, cost ledger proves zero duplicate spend.
- **Gate:** One hundred injected crashes produce zero duplicate side effects.

### M7 — The console a human actually uses · 16 hrs

A Next.js incident console. Live agent status as the four specialists work. The evidence
each one found. Ranked hypotheses with their supporting and contradicting facts. And the
control that matters: approve, reject, or edit the proposed remediation.

Stream tool-call status, not just tokens. Watching four agents work in parallel is what
makes the architecture legible to someone who has not read your code — which, in an
interview, is everyone.

- **Layers:** L6
- **You build:** Server-sent events from FastAPI, a live incident view, an evidence panel,
  the approval control wired to the M6 durable gate, and an incident timeline reconstructed
  from traces.
- **Ships:** You approve a remediation from the browser an hour after the run paused, and it
  resumes.
- **Gate:** Someone who has never seen the repo can follow a live incident without
  narration.

### M8 — Governance, and paying less for the same answer · 16 hrs

Two things at once, because they are both about control. **Governance:** tool allowlists per
role enforced by OPA, PII redaction at the boundary, prompt-injection screening on
everything retrieved — log content is untrusted input — and an append-only audit log of who
approved what. **Routing:** a small local model for triage and classification, a larger
hosted model only for synthesis. Both open weights.

The injection screening is not theoretical here. Plant an instruction inside a log line the
agent will read and prove it does not follow it. Very few portfolios contain that test.

- **Layers:** L1, L5, L7
- **You build:** OPA policies over tool calls, Presidio redaction, an injection test suite
  mapped to the OWASP LLM Top 10, an immutable audit log, and LiteLLM task-based routing
  with per-incident budget ceilings.
- **Ships:** Cost per incident down substantially at equal accuracy, plus a denied tool call
  with an auditable reason.
- **Gate:** The agent refuses a planted instruction, and the refusal is visible in the audit
  log.

### M9 — Score against the published baselines, then write it down · 12 hrs

Run the full RCAEval split in CI and report top-1 accuracy, top-3 accuracy and evidence
coverage directly next to the fifteen baselines the benchmark already publishes. State
plainly which baselines you beat, which beat you, and on which fault classes you lose. A
regression gate fails the build when accuracy drops or cost per incident rises. Load test at
twenty concurrent incidents.

Comparing against published baselines is the whole payoff of the M1 correction. "My agent
gets 61% top-1" means nothing on its own; "61% top-1 against a 54% multi-source baseline,
losing specifically on code-level faults" is a real engineering result, and it is a
conversation an interviewer can have with you.

Include the paragraph on **what does not work yet and why**. It wins more interviews than
any other section, because it is the one thing a fabricated project cannot contain.

- **Layers:** L7
- **You build:** A benchmark runner over the full split, a results table against published
  baselines broken down by fault class, a judge calibrated against labels with the agreement
  rate reported, a GitHub Action enforcing quality and cost budgets, and a load generator.
- **Ships:** A pull request that CI rejects for degrading quality — the single most
  convincing artifact in the repo.
- **Gate:** Your numbers sit beside published ones, including where you lose.

---

## 5. Layer coverage by milestone

Read down a column to see what a milestone touches; read across a row to see when a layer
becomes real. Every layer is hit at least twice — once thin, once properly — which is how
the vertical-slice rule shows up in practice.

| Layer | M0 | M1 | M2 | M3 | M4 | M5 | M6 | M7 | M8 | M9 |
|---|---|---|---|---|---|---|---|---|---|---|
| L1 Model infra | thin | | | | | | | | full | |
| L2 Runtime | | thin | | | | | full | | | |
| L3 Memory & data | | | | | full | | | | | |
| L4 Orchestration | | | | thin | | full | full | | | |
| L5 Tooling | | | full | | | | | | full | |
| L6 Applications | | | | | | | | full | | |
| L7 Obs & governance | thin | full | | thin | thin | thin | | | full | full |

---

## 6. One repository, laid out once

Sentinel is a single repo, not ten. The milestone structure lives in the build log and the
git history, not in separate projects — that is the whole difference between this and the
fifteen-project plan.

### Layout

```text
sentinel/
  src/sentinel/
    graph/         the LangGraph state machine
    agents/        supervisor + four specialists
    retrieval/     hybrid search, rerank, memory
    workflows/     Temporal workflows + activities
    policy/        OPA integration, redaction
    api/           FastAPI + SSE
    queries.py     hand-written SQL, named
  mcp/             four MCP servers
  chaos/           injector + ground-truth ledger
  evals/           golden set, judges, CI gate
  console/         Next.js incident console
  migrations/      numbered .sql files
  BUILD_LOG.md     one entry per milestone
  docs/adr/        decisions and what you rejected
```

### The seven numbers, kept current

These live at the top of the README from M3 onward and get updated every milestone. **If
one is blank, that is what you build next.**

1. Top-1 and top-3 hypothesis accuracy on the golden set
2. Cost per incident, in dollars
3. Time to first ranked hypothesis, median and p95
4. Unsafe-action rate — how often a human rejected a proposal as dangerous
5. Behaviour under concurrency — at what load it degrades
6. What it refuses to do, and how that is enforced
7. **Business impact** — on-call minutes saved per incident, or the share of incidents
   where the top-ranked hypothesis was accepted by the human

Number 7 was added after reading Dynatrace's *AI Observability 101*, whose seven-layer
observability stack maps almost exactly onto the seven layers above — with one layer this
plan lacked: **business impact**. Every other number here is technical. Without this one
there is no answer to "did it actually help anyone?", which is the only question a
non-engineer will ask.

Reuse the five definition-of-done gates already written in
`agentic-program/docs/02-definition-of-done.md`. They are good, and they apply per milestone
here rather than per project.

---

## 7. Tool choices, decided once

The overwhelm is manufactured — every reel needs a new tool to justify existing. Pick the
middle column, delete the bookmarks, and **do not re-evaluate until M9**. The concepts
transfer; the syntax is a weekend.

| Layer | Your pick | Why this one | Later, not now |
|---|---|---|---|
| L1 | LiteLLM + Ollama | One API across providers, so swapping models is a config line and not a refactor. | vLLM, SGLang, TGI |
| L2 | Docker + Temporal | Durable execution is the rarest skill here and the easiest to demonstrate convincingly. | Ray, Firecracker |
| L3 | Postgres + pgvector | One database for state, queues and vectors. Ship first, shard never. | Qdrant, Weaviate |
| L4 | LangGraph | Explicit state machine, real checkpointing, native interrupts. Teaches the model, not a wrapper. | CrewAI, AutoGen, Agno |
| L5 | MCP python-sdk | The interop layer everything speaks now. Tools you write once run in any client. | Composio, Arcade |
| L6 | FastAPI + Next.js | Streaming and interrupts are the interesting parts, and you control both ends. | Chainlit, Streamlit |
| L7 | Langfuse + Ragas + OPA | Self-hostable and OpenTelemetry-native, with evals that run in CI. | Phoenix, Opik, promptfoo |

LangChain is worth knowing as vocabulary — loaders, retrievers, the expression language —
but build control flow in LangGraph. LangSmith and Langfuse solve the same problem; Langfuse
self-hosts and speaks OpenTelemetry, which is the better answer in an interview.

Everything here matches the conventions already written in
`agentic-program/docs/01-conventions.md`, so that document stays valid.

### A note on models

Three properties get conflated constantly. They are independent:

| Property | What it means | Example |
|---|---|---|
| **Open weights** | the model itself is open | Llama, Qwen, Mistral, DeepSeek |
| **Local vs hosted** | where it runs | your Ollama ↔ someone's API |
| **Free vs priced** | who pays | Ollama `$0` ↔ any API, cents |

You can run an **open-weights model on a paid endpoint** — Groq, Together, Fireworks,
OpenRouter, DeepInfra, HF Inference. Open model, someone else's GPU, non-zero cost. So
"exercise the cost path" never implies a closed model.

**Sentinel is model-agnostic, and the stack is entirely open source.** The model is one
pluggable slot: every call goes through `llm.complete()` and the model name comes from
config, so swapping is an environment variable, never a code change. That is the entire
reason L1 exists as a layer.

**Use open weights throughout.** Where this plan describes a two-tier split (L1, and the
routing half of M8), it means *small-local versus large-hosted* — Llama 8B on Ollama for
triage, a 70B open-weights model on a priced host for synthesis. Same cost-delta lesson,
no closed model anywhere in the system.

> The M0 scaffold shipped with `primary_model = "anthropic/claude-sonnet-5"`. That was a
> careless default, not a design decision, and it is why the primary path never executed —
> every early run failed over to the local fallback. Corrected; see `OPEN_QUESTIONS.md`.

### Repositories to read, not fork

Read these for how they structure state and failure. Check the last-commit date before
investing time; this ecosystem moves fast.

| Milestone | Repository | Read it for |
|---|---|---|
| M1 | `phamquiluan/RCAEval` | Your eval set and your baselines — 735 cases, 15 published methods to score against |
| M1 | `phamquiluan/awesome-failure-diagnosis` | The reading list for this whole problem space, curated |
| M1 | `open-telemetry/opentelemetry-demo` | The system under test, and how real telemetry is shaped |
| M1 | `chaos-mesh/chaos-mesh` | Fault injection primitives you wrap in your CLI |
| M2 | `modelcontextprotocol/servers` | The best available examples of tool schema design |
| M3 | `langchain-ai/langgraph` | Typed state, checkpointers, interrupts |
| M4 | `microsoft/graphrag` · `getzep/graphiti` | Multi-hop retrieval and temporal knowledge graphs |
| M5 | `Tracer-Cloud/opensre` | The closest prior art. Read it only after M5, then write an ADR on where you differ |
| M5 | `All-Hands-AI/OpenHands` | The most complete open agent product to read end to end |
| M6 | `temporalio/samples-python` | Durable execution, idempotency, resume semantics |
| M7 | `assistant-ui/assistant-ui` · `vercel/ai` | Streaming tool-call state into a UI |
| M8 | `microsoft/presidio` · `open-policy-agent/opa` | Redaction and policy enforcement at the boundary |
| M9 | `explodinggradients/ragas` · `promptfoo/promptfoo` | Metrics and red-teaming that run in CI |

---

## 8. What you demo at the end

Four minutes, in this order.

1. Inject a fault live with the M1 CLI. Nothing is pre-recorded and nothing is staged.
2. Show the alert land and four agents light up in parallel in the console.
3. Show the ranked hypotheses, each with supporting and contradicting evidence.
4. Reject the top proposal, to show the gate is real and the agent cannot act alone.
5. Kill the orchestrator process. Restart it. The incident resumes exactly where it paused.
6. Open the Langfuse trace and show what the whole incident cost.

That sequence answers, without you saying a word about it, every question an interviewer has
about orchestration, durability, governance and observability. It is also the reason to
build one system rather than fifteen: no fragment can produce this.
