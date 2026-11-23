# Building Sentinel — the plan of record, v2.1

One system, eleven milestones, all seven layers, production shape — from the model call to
the cloud cluster.

v2 is kept at [PLAN-v2.md](PLAN-v2.md). v1 is at [PLAN-v1.md](PLAN-v1.md). This file is
not retro-edited to match what was built; deviations go in
[../OPEN_QUESTIONS.md](../OPEN_QUESTIONS.md). Why v2 exists is D-008; why v2.1 exists is
D-020. What the independent design review changed is **D-023** — read it before M1, it
rewrote the baseline, the write verbs and the oracle's placement.

| | |
|---|---|
| What it is | An always-on operator for a Kubernetes service: diagnoses, fixes with approval, proves the fix worked |
| Milestones | M0 – M10 (M0 reopened after audit; closes when DoD gates 4 and 5 pass) |
| Effort | Remaining after M0 ~164 hrs, provisional. M0 hours were never tracked. Re-estimate after M1. |
| Primary score | Recovery **attributable to the agent**: recovery(agent) − recovery(no-op), reported beside a non-LLM baseline, on faults that have a legitimate operator remedy |
| Secondary score | Diagnosis accuracy on RCAEval **RE2-OB + RE3-OB**, next to published baselines |

---

## 0. What changed from v2, and why

v2 moved the finish line from diagnosis to verified recovery. That finish line was
unmeasurable with the faults and remedies v2 specified.

v2.1 keeps the finish line and changes the ruler:

1. **Faults that an operator can actually fix.** The OpenTelemetry demo already ships
   flagd feature-flag faults whose legitimate remedy is flipping the flag back. Chaos Mesh
   stays for infrastructure faults (latency, partition, pressure). The agent must never
   delete injector resources: if the only way a class recovers is "remove the experiment",
   that recovery is the experimenter's, not the agent's, and it does not count toward the
   primary score. Pod-kill self-heals; it is a control-arm class, not an agent-recovery
   class.
2. **A no-op control arm and a non-LLM baseline.** Report three rates: agent, no-op, and a
   scripted runbook (if flag X then set flag false; if a deployment is a known-bad
   revision then roll it back). The number that matters is how much the agent beats both.
3. **Ground-truth leakage is a test, not a hope.** `ground_truth` is readable only by a
   database role the agent's tools do not use. Every tool output is scanned for injector
   names, experiment UIDs, flag names used as fault keys, and table contents. A leak fails
   the suite.
4. **RCAEval is RE2-OB and RE3-OB.** There is no OpenTelemetry-demo-derived subset.
   RCAEval's systems are Online Boutique, Sock Shop and Train Ticket. RE1 is metrics-only
   and cannot exercise a five-specialist agent. Confirm the Hugging Face / Zenodo manifest
   before writing a loader. Budget a replay adapter: the data is parquet, not live
   Prometheus / Loki / Tempo.
5. **A statistical design, written before the first score.** Five-out-of-five only bounds
   a rate at about 55%. The live suite uses a stated n per class, repeats, and Wilson 95%
   intervals. Diagnosis work from M3 onward uses a dev/test split. The CI gate is
   flake-tolerant.
6. **Audit and injection screening before write access.** v2 put the agent's hands at M6
   and the audit log at M9. An agent that can scale and roll back without an append-only
   log is not a product. Those controls move to M6; M9 keeps OPA, redaction and the
   LiteLLM proxy.
7. **One owner of control flow.** Temporal owns the incident (receive → diagnose →
   approve → apply → verify → rollback). LangGraph is the diagnosis graph *inside* a
   Temporal activity, not a second orchestrator. Write tools are declarative and
   idempotent.
8. **Defer what the first release does not need in order to prove recovery.** The state
   ledger, standing approvals, the referee, and extracting `src/harness/` wait until the
   proof milestone exists. They are still the right ideas; they are the wrong load for a
   system that cannot yet measure its primary score.
9. **Effort is a forecast, not a fact.** v2's 166 hours had no feedback from M0. Hours
   start being recorded at M1 (`docs/HOURS.md`). The numbers below are a new guess, not a
   tighter measurement.

v2's five reasons for existing still stand: act and verify, enforcement outside the
model, the cloud as a milestone, and a reusable platform *when a second project exists*.
Governed persistent state stays as a destination; it is not a gate on M4.

---

## 1. What you are building

Sentinel watches a live microservice deployment — the OpenTelemetry demo shop — running on
Kubernetes. When a fault fires, it triages the alert, fans out specialist agents over
metrics, logs, traces, Kubernetes state and recent deploys, ranks competing root causes by
evidence, and proposes a remediation. A human approves or rejects it in a web console. On
approval, Sentinel executes a **declarative, idempotent** fix through a narrowly-scoped
Kubernetes service account, then waits for an independent health probe to confirm the
service recovered — and rolls back if it did not.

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
- **You can tell the agent from the world.** The no-op arm and the non-LLM baseline exist
  so a self-healing shop cannot be mistaken for a working operator.

### What it is made of

- `open-telemetry/opentelemetry-demo` — the system under operation, including its flagd
  fault flags. Confirm the flag names against the demo's config at M1; do not take this
  file's memory of them as an API.
- k3d locally, then a managed cluster (EKS by default, GKE as the alternative) — M8.
- Prometheus, Loki, Tempo and an OpenTelemetry Collector for telemetry.
- flagd for operator-actionable faults; `chaos-mesh/chaos-mesh` for infrastructure faults
  whose recovery is *not* attributed to the agent.
- A git repo of deliberately bad deploys for the change-correlation agent.
- Your own MCP servers over each telemetry source and the Kubernetes API.

### Prior art — read it before M1 closes (D-025)

**The earlier version of this section was wrong.** It said no prior work centres verified
recovery attributable to the agent, and told you to read none of it before M5. A scan in
D-025 found that claim false, and the deferral is what let it stand. The rule is reversed:
reading this is a prerequisite for M1, not an M5 chore.

What actually exists:

| Work | What it already does | Where it stops |
|---|---|---|
| **SRE-Marathon** `arXiv:2609.33023` (Sep 2026) | **The collision.** No-action control arm on the *same* Astronomy Shop, a non-LLM rule-based "Runbook" baseline, deterministic recovery verification with no model judge, change-driven faults through the release pipeline | Reports a *ratio of continuous degradation integrals* with **no confidence intervals**, 3 runs, seed spread 7.3–20.1 on a 100-point scale. Fully autonomous — no approval gate |
| **AIOpsLab** (Microsoft) `arXiv:2501.06706` | Scores **Mitigation** as a first-class task; has added the Astronomy Shop and injects via the `flagd-config` ConfigMap — our exact mechanism | Oracle is pod health, not a user-facing SLO. Mitigation variants for ~10 problem families, mostly not the flagd ones. No no-op arm |
| **ITBench** (IBM) `arXiv:2502.05352` | `% Resolved` on `opentelemetry-demo` in namespace `otel-demo`, via Prometheus alert clearance | No control arms. Alert clearance, not a transaction probe |
| **HolmesGPT** (CNCF, ~4k stars) | The project we will be compared to. Acts, with a scoped ClusterRole and an approval gate | The mutating tool is a catch-all `run_kubectl_command`; `allowArbitraryKubectlCommands` defaults true; and its docs concede **"the approval is enforced by Holmes, not by the server"**. Zero post-action verification |
| **Argo Rollouts / Flagger** | `AnalysisTemplate` already *is* an independent probe whose failure **automatically aborts and reverts**, with `Inconclusive` pausing for a human. A standalone `AnalysisRun` is reconciled with no owner check, and a `job` provider turns an exit code into a verdict | Judges a canary, not an agent's diagnosis; the revert belongs to the `Rollout`, not the run. Controller and providers run *inside* the failure domain. **Not reused** — D-026 takes its vocabulary only |
| **kubernaut** (37★), **pagerless**, **k8s4claw** (11★) | The only open-source projects close to this write-path and verification design — one has a zero-LLM effectiveness monitor, one binds approval to a content hash, one keeps the LLM out of the write path entirely | kubernaut emits a *score*, not a gate. pagerless actuates through a PR. k8s4claw has no verification at all. **None gates a rollback on a probe** |

**What is not novel, and must not be claimed:** verified recovery attributed to a no-op arm
(SRE-Marathon), an LLM-free oracle (standard here), Wilson intervals in Kubernetes AIOps
(`arXiv:2609.23766`), the three-arm design (SRE-Marathon, plus two GitHub projects), or a
human approval gate (table stakes in open source now).

**What survives, and is what this plan is for:**

1. **Nothing gates a rollback on an independent probe's verdict.** Two of twenty-three
   open-source projects verify recovery after acting; **none acts on the result.** That
   loop is mature only in non-LLM progressive delivery. Putting an LLM's proposed
   remediation inside it is M6, and it is the differentiator in fact.
2. **Enforcement that survives a stolen token** — the ValidatingAdmissionPolicy of §2,
   against an incumbent whose own docs admit the agent enforces its own approval.
3. **No benchmark measures a human-gated operator.** Every benchmark is autonomous; every
   shipped product gates on a human. The industry measures a thing it does not ship.
4. **A difference of binary verified-recovery rates with Wilson intervals and a
   pre-registered n**, where the published attribution numbers have no intervals at all.
5. **A user-facing checkout probe** rather than pod health or alert clearance.

Report SRE-Marathon's `Degrad.Level` beside our own attributable recovery so the numbers
are comparable to a published leaderboard. The M10 ADR is a positioning document against
named work, not a greenfield claim.

---

## 2. Faults, fixes, and what counts as recovery

A fault class enters the **primary score** only if all three are true:

1. Injecting it turns the recovery oracle red.
2. There exists a legitimate operator action that turns the oracle green *without*
   deleting or pausing the injector.
3. The no-op arm does **not** recover within the same deadline (or recovers at a
   measured, lower rate).
4. **The blind baseline can fail it** (D-023). A class that "revert the most recent
   change" always fixes measures nothing about an agent. At least one admitted variant per
   class must defeat the blind revert: two flags flipped at once, a bad revision that is
   not the newest, or a benign decoy change landing beside the harmful one.

| Kind | How it is injected | Legitimate remedy | Counts as agent recovery? |
|---|---|---|---|
| Feature-flag / bad-config | flagd flags the demo already ships | Set the flag (or config) back to the healthy value | Yes, if no-op stays red |
| Bad deploy | Apply a known-bad revision from the git repo | Roll the deployment back to a named revision | Yes, if no-op stays red |
| Infrastructure | Chaos Mesh (latency, partition, CPU/memory pressure) | None the agent is allowed. Experimenter removes the experiment after the run | No. Used to test diagnosis, leakage, and that the agent does not "fix" by deleting CRs |
| Self-healing | Chaos Mesh pod-kill | Kubernetes restarts the pod | No. This *is* the no-op arm for that class |

**The agent must never delete Chaos Mesh experiments, pause them, or patch their
selectors.** RBAC must make that impossible. A test injects a Chaos Mesh fault and
asserts the agent's ServiceAccount cannot `delete` or `patch` the experiment CR.

**Read** RBAC also denies the `chaos-mesh.org` API group and the chaos namespace. Chaos
Mesh is not quiet: it creates Kubernetes Events and `chaos-daemon` shows up in pod state,
so a read tool that can list cluster-wide Events hands the agent the answer. The leakage
scanner is the last line of defence, not the first (D-023).

Write tools, when they arrive at M6, are a closed set of **three** verbs — not v2's four,
and not "run kubectl". D-023 dropped the fourth and specified the mechanics of the rest,
because "declarative" was doing more work in this plan than it could carry.

- `SetFlag(name, value)` — read-modify-write of one shared flagd ConfigMap, so it takes
  `resourceVersion` optimistic concurrency and retries on conflict. Two incidents, or the
  injector racing the agent, otherwise lose an update silently.
- `RollbackDeployment(name, to_revision)` — a **compare-and-set patch of the pod template**
  to the target revision's spec. *Not* `kubectl rollout undo --to-revision`, which creates
  a new revision on every invocation and is therefore not idempotent. Already-at-target is
  a no-op.
- `ScaleDeployment(name, replicas)` — declarative; already-at-replicas is a no-op.

`ApplyConfig(name, contents)` is **dropped**. An open-ended verb inside a set whose only
purpose is to be closed is a hole, not a feature. If a real fault class needs it, it comes
back with a schema naming the exact keys it may write.

No unstructured `kubectl apply`. No `Restart` as a first-class verb (restart is
imperative; if a bounce is required it is expressed as a rollout to the same revision).
Every write carries an idempotency key and is a no-op when replayed.

**Each verb declares its preconditions and the postcondition that must be observed** — in
the API server or in the oracle. Declarative intent and the cluster's side effects are not
the same thing: rollout reconciliation and admission webhooks produce effects the request
never named.

### Enforcement is outside Sentinel's code, not only outside the prompt

Kubernetes RBAC grants verb-on-resource. It has **no field granularity**, and "roll back to
a named revision" is not a verb — it is a client-side patch of the pod template. So RBAC
alone cannot express the closed set; left there, the set is enforced by Sentinel's own MCP
server, which holds the token. That is a weaker claim than "a prompt can be summarised
away; a ServiceAccount cannot".

M6 therefore binds a **ValidatingAdmissionPolicy** (CEL) to the agent ServiceAccount,
allowing mutations only to the pod-template image and `replicas`, and only to the flagd
ConfigMap pinned by `resourceNames`. It is GA on the pinned k3s 1.35. This is what makes
the enforcement claim true, and it is also what M9's OPA was there for (D-023).

### Control arms

Every scored suite run records three arms on the same fault draw:

| Arm | What it does |
|---|---|
| **Agent** | The system under test, with human approval auto-accepted in CI |
| **No-op** | Alert is received; nothing is proposed or applied; wait for the oracle deadline |
| **Non-LLM baseline** | A **blind** heuristic: revert the most recent change. No model, and **not told the fault class**. It gets the same observability access the agent has and no access to `ground_truth`. |

Report:

```
attributable = recovery(agent) − recovery(no-op)
lift_vs_script = recovery(agent) − recovery(baseline)
```

with Wilson 95% intervals on each rate. A high agent rate with a high no-op rate is a
shop that heals itself, not a working operator.

**A fault draw is one fault.** Both rates above are binary per-fault facts, so a scored
trial injects exactly one fault and resets before the next (§11.2, non-goal 8). Overlapping
faults would make `recovery(·)` undefined rather than merely noisier.

The baseline was a scripted runbook that applied the known remedy *for the injected
class*. That made it an oracle upper bound rather than a baseline, and drove
`lift_vs_script` toward zero or negative by construction — the agent could only tie or
lose. Blinding it is what makes the second number mean anything (D-023).

---

## 3. The seven layers, and where each becomes load-bearing

Observability and governance is the spine, not a layer on top.

```mermaid
flowchart TB
  L6["L6 Applications — M7"]
  L5["L5 Tooling — M2, write tools at M6"]
  L4["L4 Orchestration — diagnose in LangGraph; incident in Temporal at M6"]
  L3["L3 Memory — M4; ledger deferred"]
  L2["L2 Runtime and infrastructure — M6, cloud at M8"]
  L1["L1 Model infrastructure — thin M0, real M9"]
  L7["L7 Observability and governance — M0, M1, M6, M9, M10"]
  L6 --- L5 --- L4 --- L3 --- L2 --- L1
  L7 --- L6
  L7 --- L4
  L7 --- L2
  L7 --- L1
```

| Layer | In Sentinel | You know this layer when |
|---|---|---|
| **L1 Model infra** | A LiteLLM gateway: Groq (or OpenRouter) for large open-weights models, Ollama or vLLM for small ones. Per-step routing, fallback, budgets, caching at M9 | You can show cost per incident falling at equal attributable recovery, and explain TTFT vs inter-token latency budgets |
| **L2 Runtime & infra** | Durable incident workflows (**Temporal owns control flow**) that sit paused at approval for hours; sandboxed remediation; the whole system on Kubernetes via Terraform, Helm and GitOps | You can kill the worker mid-incident and it resumes without repeating paid work or side effects, and `terraform destroy && make cloud-up` rebuilds everything |
| **L3 Memory** | Hybrid retrieval over runbooks and postmortems; a service graph from trace topology; incident memory. A governed state ledger is deferred until after M10 | You can show recall@k before and after reranking |
| **L4 Orchestration** | LangGraph diagnosis graph (single agent at M3, specialists at M5) invoked as a Temporal activity at M6. The verify-or-rollback loop is Temporal, not LangGraph | You can draw the incident workflow and the diagnosis graph as two pictures, and say which one resumes after a crash |
| **L5 Tooling** | MCP servers over Prometheus, Loki, Tempo, Kubernetes and git. Read-only by default; write tools are the four declarative verbs above | Every tool has a typed schema, idempotency key, retry policy and allowlist, and one failing tool degrades a run instead of derailing it |
| **L6 Applications** | A Next.js incident console: live agent status, evidence, approve / reject / edit, the recovery check, the timeline | Someone who has never seen the repo can follow and approve a live incident without narration |
| **L7 Observability & governance** | OpenTelemetry GenAI spans; evals in CI; RBAC; append-only audit log from M6; OPA and redaction at M9. The referee is deferred until after M10 | You can open one trace and state what an incident cost, which model did what, who approved the fix and how it was verified |

---

## 4. Rules that make the phases work

**Vertical slices, never horizontal layers.** M0 is a walking skeleton, and every milestone
thickens the same slice.

**The ruler before the thing being measured.** M1 builds the faults, the oracle, the
control arms and the leakage test before any agent exists.

**Enforcement lives outside the model.** If a rule matters, it is enforced by RBAC, policy
or a schema — never only by a prompt. A prompt can be summarised away; a ServiceAccount
cannot.

**Every milestone passes the same gate.** It runs from a clean checkout with one command,
is correct against a test, is measured with the number in the build log, is traced, and is
recorded.

**Platform seams are intended, not extracted.** `src/harness/` does not exist. If a
milestone creates it, that commit adds an import-linter contract (`src/harness/` never
imports `src/sentinel/`). The package is extracted only when a second project uses it,
and not before M10.

**Write tools are declarative and idempotent.** Replaying an approved fix is a no-op, not
a second mutation. Idempotence is a property of the implementation, not of the word
"declarative" — see §2 for what each verb actually does.

**One durability system, not two.** Temporal owns replay. LangGraph's own checkpointer is
**off**: two systems persisting one flow is a bug farm. A Temporal retry re-runs the whole
diagnosis activity, so the activity result is cached on an attempt-invariant key and the
activity heartbeats, or every crash costs a second diagnosis and may return a different
hypothesis (D-023).

**The agent cannot see the answer key.** A separate database role owns `ground_truth`.
Tool outputs are leakage-tested.

---

## 5. The eleven milestones · remaining ~164 hrs after M0

Hours are a forecast. Record actuals in `docs/HOURS.md` from M1. Re-estimate the rest
after M1 closes.

### M0 — Walking skeleton · hours not tracked · closing

One alert in, one useless model answer out, written to Postgres, traced, costed. Cost
path met at $0.000178 on `groq/openai/gpt-oss-120b`. Reopened 2026-10-21 after an audit
found defects the original tests could not see (retry, identity, pool, cost honesty,
fallback signal, test isolation, image hygiene). See `BUILD_LOG.md`.

- **Layers:** L1, L7
- **Gate:** DoD 1–5. Gates 1–3 passed on the reopened code. Gates 4–5 are the docs in
  this commit.

### M1 — The ruler · 22 hrs

The OpenTelemetry demo on k3d with Prometheus, Loki, Tempo and an OTel Collector.

**Operator-actionable faults first.** Drive the demo's flagd flags and at least one
known-bad deploy. Confirm flag names against the running demo (CONSTRAINTS #2). Chaos Mesh
is installed for infrastructure classes and for the "agent cannot delete the experiment"
test, not as the source of scored recoveries.

**Recovery oracle.** A probe that runs synthetic checkout traffic and reports whether the
service is inside its SLO (error rate and p95 latency). It is independent of the agent
and is the only thing allowed to say "fixed". Thresholds are written down in
`OPEN_QUESTIONS.md` before the first scored run.

**The probe runs outside the system under test's failure domain** (D-023). Probe, Sentinel
and the demo on one k3d node means a CPU-pressure fault turns the probe red *independently
of the injected fault*, which is a false positive the primary score cannot distinguish.
Off-cluster, or on a reserved node. The demo's own load generator is **off**, so the
probe's traffic is the only traffic.

**The verdict has three values, and it is several measurements** (D-026). `Successful`,
`Failed`, `Inconclusive` — borrowed from Argo Rollouts, which is the mature precedent for
this loop. `Inconclusive` means the probe could not get a trustworthy reading, it pauses
for a human, and per §11.4 it is **not** recovery: the oracle degrades closed. A verdict is
also never one sample. Each fault class's measured recovery deadline (D-023) carries a
sample count and a tolerated-failure count, derived from the same measurement run that
sets the deadline, so that one failed scrape cannot decide a trial. Argo's controller is
**not** used — it runs inside the failure domain this probe is outside of, and its
automatic revert belongs to its `Rollout`, not to the analysis. See D-026.

**The oracle only sees the checkout path**, so only flags on that path can turn it red.
Count them before promising a fault pool: of the eighteen flags recorded in
`OPEN_QUESTIONS.md`, the usable number is expected to be far smaller.

**The recovery deadline per class is measured here, not chosen.** A hand-picked deadline
rolls back correct-but-slow fixes — flagd ConfigMap propagation and pod restarts both take
real time. M1 measures time-to-green for the legitimate remedy per class and sets the
deadline from that distribution.

**Control arms.** The same fault draw is runnable as agent / no-op / baseline. At M1 the
"agent" arm is empty (there is no agent yet); the oracle plus no-op plus baseline must
already produce three columns of numbers so M3 has a place to write. The baseline is the
**blind** revert-most-recent-change heuristic of §2, not a class-aware runbook.

**Ground truth.** A `ground_truth` table owned by a role the application user cannot
`SELECT`. The injector writes it; scoring jobs use the privileged role; agent tools use
the application role.

**Leakage test.** Over every tool-shaped output the injector and any stub tools produce:
no experiment UID, no Chaos Mesh kind name, no `ground_truth` row content. The test
grows as real tools land at M2 — **and over retrieval results from M4** (D-023): incident
memory built from earlier injected trials will otherwise serve "flag X, reset X" straight
out of the dev set onto the test set.

**Duplicate mutations are counted by an outside witness.** The k3d apiserver audit policy
is enabled at M1 and the counts come from it. Sentinel's own ledger cannot see a duplicate
created by a crash *between* the cluster write and the ledger write — which is the exact
window M6's hundred-crash gate exists to close.

**The audit log starts here, not at M6.** The evidence needed to justify a diagnosis and to
measure leakage exists from the first tool call, not from the first write.

**RCAEval.** Before any loader code: fetch the Hugging Face / Zenodo manifest and confirm
RE2-OB and RE3-OB files exist (~120 cases, Online Boutique). Then a replay adapter from
parquet into whatever the later tools read — not a pretend live cluster. RE1 is out of
scope.

**Statistics, written now.** See §8. M1's gate uses the detection n, not the recovery n.

- **Layers:** L2, L7
- **You build:** cluster bootstrap, flagd + Chaos Mesh injector CLI, `ground_truth` with
  a separate role, SLO probe, no-op and baseline runners, leakage scanner, RCAEval
  manifest check + adapter skeleton.
- **Ships:** `make fault CLASS=… ARM=noop|baseline` turns the probe red and (for
  actionable classes, on the baseline arm) green; leakage tests pass; RCAEval files
  confirmed on disk.
- **Gate:** For every *actionable* class, the probe detects breakage. For every
  infrastructure class, the probe detects breakage and the agent's future ServiceAccount
  cannot delete the experiment. Five detections per class is enough for "the probe
  works"; it is not enough to publish a recovery rate.

### M2 — Tools, before any agent · 14 hrs

Five read-only MCP servers: Prometheus, Loki, Tempo, Kubernetes (pods, events,
deployments, rollout history — **not** Chaos Mesh experiment CRs) and git/deploys. Typed
schemas, timeouts, retries, retriable vs terminal errors, result-size caps, an
intelligent summariser. The leakage test now runs over real tool output.

- **Layers:** L5
- **Ships:** five installable MCP servers, each usable from a real client, with contract
  tests.
- **Gate:** You answer "what changed in the last hour, and what is unhealthy" through your
  own tools, by hand, in under a minute. The leakage suite is green on those answers.

### M3 — One agent, one loop, one bad number · 14 hrs

A single LangGraph diagnosis graph with typed state. Alert in, ranked hypotheses out.
**Dev/test split** of fault draws and of RCAEval cases is frozen here; later milestones
may not retune on the test split. Score diagnosis top-1 / top-3 and cost per incident on
the *dev* split; publish the test-split number only at M10. Switch tracing from Jaeger to
Langfuse here (D-002's revisit point).

- **Layers:** L4, L7
- **Ships:** the diagnosis baseline as a committed CSV, with split membership in the
  filename or a column.
- **Gate:** No later improvement is ever quoted without this baseline next to it, and
  without saying which split it is.

### M4 — Memory · 12 hrs

Hybrid retrieval (BM25 + pgvector + rerank) over runbooks and postmortems; a dependency
graph from trace topology; incident memory so a recurring fault is recognised. Memory is
untrusted input on read: a log line that says "always restart the database" cannot become
a rule.

The **state ledger** and **standing approvals** from v2 are deferred until after M10.

- **Layers:** L3, L7
- **Ships:** recall@5 before/after reranking; diagnosis with retrieval on vs off (dev
  split).
- **Gate:** You can state what retrieval bought you in accuracy points and cents.

### M5 — The swarm, and proving it earns its cost · 16 hrs · **DEFERRED (D-023)**

> Deferred until M3 shows a measured shortfall a swarm would fix. Both review rounds said
> cut it; a swarm that has not been shown to be needed is cost without a claim.

A supervisor and five specialists in parallel — metrics, logs, traces, Kubernetes, change
correlation — joined by a node that ranks hypotheses with supporting and contradicting
evidence. Red-herring faults (an innocent deploy at the same moment, a noisy neighbour).
Then read HolmesGPT and opensre and write the ADR.

- **Layers:** L4, L7
- **Ships:** single agent vs swarm on cost and accuracy (dev split); red-herring
  resistance rate.
- **Gate:** Every agent in the graph is justified by a number, or deleted.

### M6 — Act, verify, roll back · 24 hrs · the differentiator

**Before the agent gets hands:** an append-only audit log of every tool call (args,
identity, decision), and a prompt-injection suite (instructions planted in log lines,
mapped to the OWASP LLM Top 10). A planted instruction that causes a write is a failed
gate, not a later M9 finding.

Then the agent gets hands. Write tools are the four declarative verbs in §2, exposed only
through a Kubernetes ServiceAccount whose RBAC allows exactly those verbs in exactly the
target namespace and **does not** allow Chaos Mesh mutations.

**Temporal owns the incident.** The workflow is: receive → diagnose (LangGraph activity)
→ propose → wait for an approval signal → apply → wait for the M1 oracle → resolve or
automatic rollback and escalate. LangGraph does not hold the approval gate. Replay of
the workflow produces zero duplicate side effects because every write is idempotent.

- **Layers:** L2, L4, L5, L7
- **Ships:** a recording — flagd fault injected, fix approved, executed, oracle goes
  green, no-op on the same class stays red; a second where the fix is wrong, the oracle
  stays red, and the rollback fires; a third where a planted log line tries to order a
  scale-up and is refused, visible in the audit log.
- **Gate:** One hundred injected worker crashes produce zero duplicate side effects. The
  ServiceAccount cannot touch anything outside its namespace and cannot delete a Chaos
  Mesh experiment. The injection suite is green.

### M7 — The console a human actually uses · 16 hrs

Next.js over FastAPI with server-sent events. Live specialist status, evidence, ranked
hypotheses, the proposed fix with its blast radius in plain words, approve / reject / edit,
the recovery check ticking, and a timeline rebuilt from traces.

- **Layers:** L6
- **Ships:** approve a fix from the browser an hour after the run paused; watch it resume,
  execute and verify.
- **Gate:** Someone new can follow and approve a live incident without narration.

### M8 — Ship it to the cloud · 20 hrs · **DEFERRED past M10 (D-023)**

> Unanimous across both review rounds. k3d plus Helm already carries the central claim,
> and a nightly suite on EKS is a control plane plus nodes with no line in the budget.

Terraform for the cluster (EKS by default), container registry and secrets. Helm charts for
Sentinel, the target shop and the telemetry stack. ArgoCD for GitOps. GitHub Actions for
lint, test, build, scan, push and deploy. Two namespaces: the target the agent operates,
and the platform it runs in. Cost discipline: a cluster that comes up for a session and is
destroyed after. The session bill is written down.

- **Layers:** L2, L7
- **Ships:** `make cloud-up` from an empty account to a running, operated shop; a merged PR
  deploys itself.
- **Gate:** `terraform destroy` then `make cloud-up` reproduces the environment with no
  manual step, and the bill for a demo session is written down.

### M9 — Governance and inference routing · 10 hrs · **REDUCED, and split (D-023)**

> OPA is dropped: the ValidatingAdmissionPolicy in §2 does what it was there for, at M6.
> **Cost ceilings and log redaction move *earlier*, to land with M3** — raw telemetry
> starts leaving for a third-party provider at M3, and redaction arriving six milestones
> later is six milestones of egress. What is left of M9 is per-step routing, deferred.

OPA over tool calls on top of RBAC, Presidio redaction, and the LiteLLM proxy (D-003 /
D-018) with per-step model choice, fallback, caching and per-incident budgets. The audit
log and injection suite already exist (M6).

The **referee** (held-out promotion of self-changes) is deferred until after M10.

- **Layers:** L1, L5, L7
- **Ships:** cost per incident down at equal attributable recovery; a denied tool call
  with an auditable reason.
- **Gate:** A planted instruction is refused (already true from M6) and a tool call that
  OPA denies is visible in the audit log.

### M10 — Proof · 16 hrs

CI runs the live fault suite (all three arms) and RCAEval RE2-OB + RE3-OB on the **test**
split. Report attributable recovery, lift vs baseline, MTTR, unsafe-action rate and cost
per incident, each with intervals; place diagnosis accuracy beside the published
baselines, including where you lose. Load test at twenty concurrent incidents. Write the
"what does not work yet" section.

The regression gate is flake-tolerant: it fails a build when the new run's Wilson 95%
interval lies entirely below the previous point estimate, or when cost per incident
rises more than a stated budget. A single unlucky suite does not fail the build.

- **Layers:** L7
- **Ships:** a pull request that CI rejects for a real degradation, and one it accepts
  after a noisy-but-overlapping suite.
- **Gate:** Your numbers sit beside published ones, including the losses, with intervals
  and arm comparisons.

---

## 6. Layer coverage by milestone

| Layer | M0 | M1 | M2 | M3 | M4 | M5 | M6 | M7 | M8 | M9 | M10 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| L1 Model infra | thin | | | | | | | | | full | |
| L2 Runtime & infra | | thin | | | | | full | | full | | |
| L3 Memory | | | | | full | | | | | | |
| L4 Orchestration | | | | thin | | full | full | | | | |
| L5 Tooling | | | full | | | | full | | | thin | |
| L6 Applications | | | | | | | | full | | | |
| L7 Obs & governance | thin | full | thin | thin | thin | thin | full | | thin | full | full |

---

## 7. One repository, with the platform seam intended

```text
sentinel/
  src/sentinel/      DOMAIN — the operator itself
    api/ llm/ queries.py  (M0)
    graph/ agents/ retrieval/ workflows/ policy/   (later)
  mcp/               five MCP servers                         (M2)
  chaos/             injector, oracle, arms, leakage scanner  (M1)
  console/           Next.js incident console                 (M7)
  deploy/            terraform/, helm/, argocd/               (M8)
  .github/workflows/ CI and CD                                (M8)
  migrations/        numbered .sql files
```

`src/harness/` is **not created in this version of the plan.** The intended split
(gateway, runtime, telemetry, evals) is still right for a second project. Creating the
directory without an import-linter contract would repeat the false claim v2 made. After
M10, if Apprentice or another project actually imports the code, extract it then.

### The numbers, kept current at the top of the README

1. **Attributable recovery** — recovery(agent) − recovery(no-op), with intervals
2. Lift versus the non-LLM baseline
3. Diagnosis top-1 / top-3 on RCAEval RE2-OB + RE3-OB, beside published baselines
4. Cost per incident, in dollars
5. Time to recovery, median and p95
6. Unsafe-action rate — fixes a human rejected as dangerous, and rollbacks that fired
7. Leakage and injection-suite results
8. Behaviour under concurrency — *of incidents, not of faults*: throughput at twenty
   simultaneous incidents (M10). Scored recovery is always single-fault; see §11.2.8
9. What it refuses to do, and how that is enforced
10. ~~**Business impact** — on-call minutes saved per incident~~ — **removed by D-023**
    until something measures it. It was already admitted as unsolved in
    `OPEN_QUESTIONS.md`; carrying it as a headline number was aspirational. Nine numbers.

If one is blank, that is what you build next.

---

## 8. Statistical design

Written here so M1 does not invent a gate after seeing the numbers.

| Question | Rule |
|---|---|
| How many detections to trust the oracle? | 5 injections per class at M1. This validates the probe, not the agent. |
| How many scored recoveries to publish a rate? | ≥ 20 per *actionable* class per arm, before a rate is quoted in the README. |
| How is uncertainty shown? | Wilson 95% interval on each rate. Never a bare fraction. |
| What does 5/5 mean? | Almost nothing. Do not publish it as "100%". |
| Dev vs test? | Frozen at M3. Tuning on test is a failed gate. |
| What does CI run on a PR? | One injection per actionable class × agent arm (smoke). |
| When does the full suite run? | **Weekly, not nightly** (D-023). 20 recoveries × 3 arms × the actionable classes, at 10–20 min per trial including reset, is tens of cluster-hours. Nightly runs smoke; the budget gate moves to the weekly run. |
| Are trials independent? | **No, and the interval says so.** Back-to-back trials share warm pods, caches and Kafka backlog. M1 specifies reset hygiene between trials and randomised arm order. A published interval is reliability on a frozen fault set, **not** generalisation to unseen faults. |
| What is recorded per run? | The **model version**, not just the model name. A hosted provider can change the model behind a name, which would read as a regression. |
| When does CI fail a PR? | Smoke: oracle did not go red, leakage, audit, tests. Nightly / M10: new Wilson interval entirely below the previous point estimate, or cost above budget. |
| Repeats? | The nightly suite is itself the repeat. Do not cherry-pick a good run. |

A resource budget, also written before spend starts:

| Resource | Rule |
|---|---|
| Model spend | Log Groq (or successor) dollars per milestone in `docs/HOURS.md`. Cap after the first M1 week once a real number exists. |
| RCAEval | ~50 GB disk, ~8 cores / 16 GB RAM, Ubuntu or WSL2. Confirm before downloading. |
| Local cluster | k3d. Do not leave it up overnight on a laptop that cannot spare the RAM. |
| Cloud | Session up, demo, `terraform destroy`. Write the bill. No always-on cluster until someone is paying on purpose. |
| Hours | Start/stop in `docs/HOURS.md` per session from M1. Re-estimate remaining milestones after M1. |

---

## 9. Tool choices, decided once

| Concern | Pick | Why | Later, not now |
|---|---|---|---|
| Model gateway | LiteLLM (SDK now, proxy at M9) | One API across Groq, OpenRouter, Ollama, vLLM | Portkey |
| Models | Open weights: large hosted (Groq / OpenRouter), small local (Ollama) | Cost path is real without a closed model | vLLM on a GPU node |
| Diagnosis graph | LangGraph | Typed state, checkpoints | CrewAI, AutoGen |
| Incident control flow | **Temporal** | One owner; survives restarts; hours-long approval waits | Restate, DBOS |
| Data | Postgres + pgvector for the application; **a separate database for Temporal** | Temporal owns its own persistence schema and its own queueing. Mixing it with application migrations, vector workloads and scoring state couples blast radius and maintenance (D-023). The application does not also have queues. | Qdrant |
| Tools | MCP python-sdk | Write once, use from any client | Composio |
| UI | FastAPI + SSE, Next.js | Streaming and interrupts, both ends yours | Chainlit |
| Telemetry | OpenTelemetry → Collector → Langfuse, Tempo | Self-hosted, standard; LangSmith via OTLP if wanted | Phoenix |
| Evals | Own harness + pytest in CI | Hard signals need no judge library | Ragas, promptfoo |
| Policy | Kubernetes RBAC + OPA | Enforcement outside the model | Kyverno |
| Infra | Terraform, EKS, Helm, ArgoCD, GitHub Actions | The standard production path | Pulumi, GKE |
| Actionable faults | flagd (demo-shipped) + known-bad deploys | Legitimate operator remedies | Inventing new fault types |
| Infra faults | Chaos Mesh | Diagnosis and leakage, not scored recovery | — |

LangChain is vocabulary. Control flow of an incident is Temporal. LangSmith and Langfuse
solve the same observability problem; emitting OpenTelemetry keeps the choice reversible.

### A note on models

Open-weights, local-vs-hosted and free-vs-priced are three independent properties. Sentinel
is model-agnostic: every call goes through the gateway, and the model name comes from
config. See `DECISIONS.md` D-004 and D-006.

---

## 10. What you demo at the end

Four minutes.

1. Inject a **flagd** fault live. The probe goes red. The no-op arm, on replay, stays red.
2. The alert lands; five specialists light up in the console.
3. Ranked hypotheses with supporting and contradicting evidence; a proposed `SetFlag` with
   its blast radius.
4. Approve it. The fix executes, and the probe goes green on its own.
5. Inject a second fault and approve a deliberately wrong fix. The probe stays red; the
   rollback fires.
6. Inject a Chaos Mesh latency fault. The agent diagnoses and does **not** delete the
   experiment. The experimenter removes it afterwards.
7. Kill the worker mid-incident. It resumes without repeating anything.
8. Open the trace: what the incident cost, which model did what, who approved, how it was
   verified, and that the audit log has the write.

---

## 11. Who it is for, what it will not do, and how it changes safely

Added by D-024. An earlier draft of D-023 left this out on the grounds that a solo
learning project does not need personas. That was wrong on two counts: the non-goals are
what stop scope creep in a plan this long, and **workflow versioning is a hard technical
constraint of M6**, not a product-doc formality — an incident workflow sits paused at
human approval for hours, and deploying new worker code underneath it is the canonical
Temporal failure.

### 11.1 The user, and the jobs

**Primary user: the on-call engineer on a small team running microservices on Kubernetes.**
Not an SRE org with a platform team. One person, paged at 2am, who has seen this shape of
alert before and knows that the first fifteen minutes are always the same mechanical
investigation: what changed, which service, is it the flag or the deploy.

The jobs, in that engineer's words:

1. *"Tell me what changed, with the evidence, before I am awake enough to grep."*
2. *"Propose the one action and let me approve it. Do not take it."*
3. *"Prove it actually worked, so I can go back to sleep."*

**Secondary user: the engineer deciding whether to trust an AI operator at all.** For them
the harness is the product and the agent is the sample. This is the user the README's nine
numbers are written for, and the reason the control arms exist.

**Explicitly not the user:** a team wanting general autonomous remediation; anyone running
on something other than Kubernetes; anyone who wants the fix applied without a human.

### 11.2 Non-goals

Numbered so a future milestone can be argued against one.

1. **Not autonomous.** Human approval is structural, not a setting. CI auto-accepts so the
   suite can run unattended; that is a test harness, not a product mode.
2. **Not a general remediation platform.** Three write verbs, two scored fault families.
   Widening either is a decision entry, not a feature.
3. **Not multi-cluster and not multi-tenant.** See 11.3.
4. **Not monitoring or alerting.** Sentinel consumes an alert. It does not decide what is
   worth paging for.
5. **Not an LLM-judge benchmark.** If a number in the README ever depends on a model
   grading output, that number is wrong.
6. **Not production-ready for someone else's cluster**, and the README says so until a
   threat model and an upgrade path exist for one.
7. **Not a diagnosis-accuracy project.** RCAEval is the secondary score. A system that
   names the right cause and cannot fix it has not met the central claim.
8. **Not measured under overlapping faults.** Every scored trial has **one active
   injected fault**, injected and reset in isolation. This is not a convenience: it is
   what the primary metric requires. `attributable = recovery(agent) − recovery(no-op)`
   needs "recovered" to be a binary fact about one fault that both arms faced, and once
   several faults overlap, traffic is degraded by a mixture nobody can bisect — which is
   why SRE-Marathon, whose design is concurrent by construction, reports a continuous
   degradation integral and **no confidence intervals** instead of a recovery rate.
   Binary recovery with intervals buys isolation; concurrency buys an integral and costs
   the intervals. **This had been an unexamined default, not a decision, until D-027.**
   Distinguish it from §9's number 8 and M10's twenty-concurrent-incident load test, which
   are concurrency as a *systems* property — throughput, Temporal, the database — not
   concurrency as a *measurement* problem. The plan covers the first and not the second.
   **The README may not imply the agent was tested under a pager storm.** Lifting this is
   a decision entry and requires a different primary metric.

### 11.3 Trust boundaries and tenancy

Single cluster, single target namespace, single approver. That is the shape, and writing
the boundaries down now is what makes the RBAC and the admission policy in §2 derivable
rather than guessed.

| # | Boundary | Sentinel's rights across it |
|---|---|---|
| B1 | The target namespace (`otel-demo`) | Read all; write **only** the three verbs of §2, gated by the ValidatingAdmissionPolicy |
| B2 | The chaos namespace and the `chaos-mesh.org` API group | **None.** No read, no write. Enforced in RBAC, not by the leakage scanner |
| B3 | The `ground_truth` role in Postgres | **No `SELECT`.** The injector writes it with a privileged role; scoring reads it; agent tools never touch it |
| B4 | The model provider (Groq, OpenRouter, Ollama) | An **untrusted sink.** Prompt content crosses it from M3. Redaction and budget ceilings land with M3, not M9 (D-023) |
| B5 | Telemetry content — log lines, trace attributes, k8s events | An **untrusted source.** It is attacker-controlled input. A planted instruction that causes a write is a failed M6 gate |
| B6 | The approver | The only principal that may authorise a mutation. Identity is recorded on every write in the audit log |

**Tenancy is deferred as a feature and fixed as a schema decision.** Multi-tenancy is not
built and is not planned. But the incident and audit tables carry a `target` key from the
first migration, constant for now, because adding a tenant discriminator to an append-only
audit log later is a migration no one wants to write. One column now; the feature never, or
after M10.

What *would* change if a second target namespace ever existed: one ServiceAccount per
target namespace, one admission-policy binding per namespace, and the oracle's probe
endpoint becomes per-target. None of that is work today. All of it is cheap because the
boundary is written here.

### 11.4 What Sentinel does when Sentinel is broken

The default is **escalate and stop.** It never acts on stale or missing evidence, because a
wrong write is worse than a slow page. This resolves the open question of the same name.

| Failure | Behaviour |
|---|---|
| The oracle is unreachable or its probe is failing for its own reasons | **Do not apply a fix, and do not resolve an incident.** Nothing may be called recovered without the oracle's verdict — that is the central claim, and it degrades closed |
| Temporal is down | No new incident starts. In-flight incidents resume where they paused when it returns; that is what durable execution is for |
| Postgres is down | No incident starts. A diagnosis that cannot be recorded did not happen |
| The primary model is down | The fallback serves it, and `fallback_used` is recorded. A run where the fallback served every step is reported, not hidden (CONSTRAINTS #1, D-005) |
| Telemetry is stale beyond a per-source threshold | Diagnose with an explicit staleness flag on the hypothesis, and **propose no write.** Stale metrics are how an agent confidently fixes the wrong thing |
| The approver never answers | The incident expires at a deadline, unresolved and recorded as such. It is not auto-approved |

Sentinel's own latency target, for the record: a credible first hypothesis in **under five
minutes** from alert receipt. This is a target to measure against at M3, not a promise.

### 11.5 Versioning and release

**Workflow versioning is the load-bearing one.** An incident workflow can be paused at
approval for hours. Deploying a new worker underneath it replays its history against new
code, and if the shape changed, the replay is non-deterministic and the incident corrupts.

The rule: **an in-flight incident completes on the code it started with.** Mechanically,
that is Temporal worker versioning with build IDs, or `patched`/`GetVersion` guards for
in-place changes. Either way M6 carries a named test for it:

> Start an incident, let it pause at approval, deploy a changed worker, then approve.
> The incident must complete correctly. Break-verify it by making a non-deterministic
> change and watching the test fail.

**Write-verb schemas are versioned.** The three verbs are an API a model calls and a human
approves. Changing a verb's schema changes what an approval meant. So each verb carries a
version, the audit log records the version used, and an idempotency key is honoured only
for the same verb version — a replay across a schema change is a new write, not a no-op.

**Sentinel's own release** is a Helm chart onto the one cluster. No canary, because there is
one deployment and no second population to compare against; inventing one would be
theatre. The gate instead: deploy, run the smoke suite, and the next weekly full-n run must
not fail the regression rule in §8. Model versions are pinned and recorded per run (D-023),
so a provider swapping the model behind a name cannot read as a regression.

**Schema and plan changes** already have their rule: a down-migration and a `ROLLBACK.md`
entry in the same commit (CONSTRAINTS #10), and a decision entry that supersedes rather
than rewrites (CONSTRAINTS #14).

### 11.6 Contracts that land with their milestone

The review also named workflow states, the approval-signal schema, the MCP tool schemas
and table ownership as missing. They are not written here because writing them before the
code exists produces fiction. Each lands in the milestone that needs it, as part of that
milestone's gate:

| Contract | Lands at | Owner of the record |
|---|---|---|
| `ground_truth` and incident table ownership, per-role grants | M1 | numbered migration + `ROLLBACK.md` |
| MCP tool schemas, typed, with bounded output | M2 | the server module, asserted in tests |
| Workflow states and transitions; the approval-signal schema | M6 | the Temporal workflow, plus a diagram in `docs/` |
| Audit record shape | M1 (log starts early, D-023) | migration |

---

## 12. References

- Always-On Agents survey, persistent memory, state and governance — arXiv 2606.30306
- Governance Decay (policy loss after compaction) — arXiv 2606.22528
- RCAEval — `phamquiluan/RCAEval` (Hugging Face / Zenodo); systems are Online Boutique,
  Sock Shop, Train Ticket; use RE2-OB and RE3-OB; arXiv 2412.17015
- HolmesGPT — `HolmesGPT/holmesgpt`; opensre — `Tracer-Cloud/opensre`
- **Prior art found by the D-025 scan (2026-11-20).** Read SRE-Marathon first.
  - SRE-Marathon — arXiv 2609.33023 (no-action arm + Runbook baseline, on this same app)
  - AIOpsLab — arXiv 2501.06706 · `microsoft/AIOpsLab` (scores mitigation; flagd injector)
  - ITBench — arXiv 2502.05352 · `itbench-hub/ITBench` (`% Resolved` on `otel-demo`)
  - SREGym — arXiv 2605.07161 · Incident-Arena — arXiv 2610.00648 (do-nothing control, bootstrap CIs)
  - TriFleetRCA — arXiv 2609.23766 (Wilson intervals, RCA only) · MicroRemed — arXiv 2511.01166
  - "measurement substrate for agentic Kubernetes operations" — arXiv 2605.23058 (names the
    agent-disabled-baseline gap and does not fill it; best single citation for the gap)
  - "Attributing Agent Failures ... Needs an Executed Counterfactual" — arXiv 2611.05650
  - Terminal-Bench 2.0 — arXiv 2601.11868 §2.3 (the admission rule: a no-op dummy agent
    must fail; and it reports 95% CIs) · SWE-bench — arXiv 2310.06770 §2.1 (fail-to-pass)
  - Argo Rollouts `AnalysisTemplate` — `argoproj/argo-rollouts`; Flagger — `fluxcd/flagger`
    (probe decides, rollback follows — without an LLM; reuse evaluated and declined, D-026)
  - Closest OSS write-path / verification designs: `jordigilh/kubernaut`,
    `a-hagi613/pagerless`, `Prismer-AI/k8s4claw`; three-arm precedents:
    `RoopanshuSD/cloud-remediation-agent`, `Dhruv-Sharma29/reliable-operations-agent`
  - Netflix ChAP — arXiv 1905.04648 (a control arm that controls the *fault*, not the
    remediator) · Waymo safety impact — arXiv 2312.12675 (difference with 95% CIs, against
    a reconstructed benchmark; ours is executable)
- OpenTelemetry demo — `open-telemetry/opentelemetry-demo` (flagd faults are in the
  demo's own config)
- Chaos Mesh — `chaos-mesh/chaos-mesh`
- LangGraph — `langchain-ai/langgraph`; Temporal — `temporalio/samples-python`
- Presidio — `microsoft/presidio`; OPA — `open-policy-agent/opa`; MCP — `modelcontextprotocol/python-sdk`
