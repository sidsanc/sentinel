# Build log

One entry per session. Each leads with what broke, because that is the part worth
remembering.

---

## 2026-08-29 — M0 scaffold, built and verified end to end

### What broke

**1. LiteLLM raises a bare `Exception` when every fallback fails.** Found on the first
live request. `litellm_core_utils/fallback_utils.py` does not re-raise the underlying
typed provider exception once all fallbacks are exhausted — it raises a plain `Exception`
with the last error embedded in the message. Our handlers caught only the typed provider
exceptions, so it sailed past both and surfaced as `500 Internal Server Error`.

That is the worst possible answer: the caller cannot tell whether retrying is worth it.
Fixed with a classifying catch-all at the model-call boundary (`_looks_terminal`), which
is a message-matching heuristic and is documented as one. Pinned by
`tests/test_failure_untyped_provider_error.py`. Now returns `503 + Retry-After` for
transient failures and `502` for permanent ones.

**2. `uv sync --no-editable` in the Dockerfile made the `./src` bind mount decorative.**
The package was copied into site-packages at build time, so the container kept running
build-time code. `--reload` did nothing, and — much worse — the first invariant
break-test *passed with the invariant deliberately removed*. Gate 2 caught this exactly
as designed. Switched to an editable install.

Worth stating plainly: without the break-verification ritual, three tests that prove
nothing would have shipped looking green.

**3. `jaegertracing/all-in-one:1.62` does not exist.** Guessed tag. Real tags jump from
1.6x; pinned `1.76.0`.

**4. Windows Application Control blocks unsigned native extension DLLs.** uv's downloaded
CPython 3.12 could not load `_ssl`; the system Python 3.14 could, but then `_tiktoken`
(imported by LiteLLM at module load) was blocked too. Not fixable in code. The app and
the tests now run in the container, where the policy does not apply. `make test` still
works on hosts without the policy; `make test-docker` is the fallback.

**5. Ollama at `localhost:11434` is unreachable from inside the container** — there,
`localhost` is the container. Switched to `host.docker.internal` with a `host-gateway`
entry for Linux.

### Invariant tests verified by breaking the code — Gate 2

Each break applied, suite run, break reverted.

- [x] Delete the alert row in the `RetriableError` handler →
      `test_alert_persisted_even_when_model_call_fails` **failed**, alone. ✅
- [x] Remove `on conflict (run_id) do nothing` from `INSERT_ALERT` →
      `test_duplicate_delivery_creates_one_alert_and_one_model_call` **failed**, alone. ✅
- [x] Write `0` instead of `result.cost_microdollars` →
      `test_cost_is_recorded_as_integer_microdollars` **failed**. ⚠️ The idempotency test
      also failed, because it asserts the cost did not double and 0 == 0 is not the
      assertion it wanted. The coupling is mild and the assertion is still correct, but
      noted: that test has two reasons to fail.

### Live verification

Run against the real stack, not just the test suite:

| Check | Result |
|---|---|
| `docker compose up -d --wait` from clean | Postgres + Jaeger healthy, migrations applied |
| `GET /health` | `{"status":"ok"}` |
| `POST /alerts` with no provider configured | `503` + `Retry-After: 5`, **alert still stored** |
| `POST /alerts` with Ollama reachable | 200, hypothesis returned |
| **Fallback fired** | requested `anthropic/claude-sonnet-5`, answered by `ollama/llama3.2` — visible as `gen_ai.response.model` on the span |
| Duplicate delivery, same `run_id` | first `deduplicated: false`, second `true`, one investigation, cost did not double |
| Trace in Jaeger | `POST /alerts` → `alert.handle` → `llm.complete`; the model call was 24276 ms of 24300 ms total |
| Cost | `0` — correct, the local model is free. Needs a hosted-model run to exercise the non-zero path. |

### Status against the Definition of Done

| Gate | State |
|---|---|
| 1 — It runs | **Pass.** Clean `docker compose up --wait`, migrations, health, smoke all verified. |
| 2 — It is correct | **Pass.** 7 tests, 0 skips. All three invariants break-verified. |
| 3 — It is measured | **N/A at M0.** No `bench/` target until M3 produces a score. |
| 4 — Someone else can use it | **Pass.** README with Mermaid diagram, limitations, `.env.example`, `docs/EXPLAIN-M0.md`. |
| 5 — It is recorded | **Pass.** This file, `OPEN_QUESTIONS.md` current. |

### Not yet done

- **The non-zero cost path is unexercised.** Every run this session used the free local
  model. *(Closed 2026-08-30 — see the next entry.)*
- `mypy --strict` and `ruff` run on the host, not in the container. *(Changed 2026-08-30:
  the host can no longer run mypy at all; `make check-docker` now runs everything in the
  container.)*

---

## 2026-08-30 — M0 gate closed

### What broke

**Groq's published model list is stale, and I trusted it.** The config was set to
`groq/llama-3.3-70b-versatile` — a string taken from memory, then "verified" by reading
Groq's docs page, which lists it as a production model. The live API disagreed:

```
litellm.NotFoundError: GroqException - The model `llama-3.3-70b-versatile`
does not exist or you do not have access to it.
```

Querying `GET https://api.groq.com/openai/v1/models` with the real key showed **no Llama
models available at all**. The docs page lags the API.

The lesson is narrower than "check the docs": **an authoritative answer comes from the
API you are about to call, not from prose about it.** One curl against `/models` would
have caught this before it was ever committed. Worth remembering at M2, when four MCP
servers start hard-coding assumptions about Prometheus, Loki, Tempo and git APIs.

Switched to `groq/openai/gpt-oss-120b` — Apache-2.0 open weights, despite the org name
in the identifier. `qwen/qwen3.8-27b` was the alternative if the naming ever causes
confusion. Both are open weights; the open/closed split is unchanged.

**Silent-failure note:** this bug was invisible from the outside. Every request returned
`200 OK` with a plausible hypothesis, because the fallback quietly absorbed it. Only the
`model` field gave it away. Any check that asserts "did it return 200" would have passed
while the primary was completely broken.

### The M0 gate — met

Same `run_id` verified in three independent places:

| Source | model | cost (µ$) | latency |
|---|---|---|---|
| API response | `openai/gpt-oss-120b` | 178 | 811 ms |
| Postgres `investigations` | `openai/gpt-oss-120b` | 178 | 811 ms |
| Jaeger `llm.complete` span | `openai/gpt-oss-120b` | 178 | 811 ms |

> **You can point at the trace and state the cost of that single request in dollars:
> $0.000178.** Gate met.

Also closed by the same run: **the primary path executed for the first time.** Every
prior run went primary-fails → fallback-answers, so the happy branch of `complete()` had
never returned. `gen_ai.request.model` = `groq/openai/gpt-oss-120b` and
`gen_ai.response.model` = `openai/gpt-oss-120b` now differ only by the provider prefix,
rather than by a whole different model.

The fallback path needs no re-proving — it is the most-exercised path in the repo, having
served every single run before this one.

### Latency, worth noticing early

| Model | latency |
|---|---|
| `ollama/llama3.2` (local, CPU) | 39,279 ms |
| `openai/gpt-oss-120b` (Groq) | 811 ms |

**48× faster.** At M5 the supervisor fans out to four specialists; at ~39 s each, a local
primary makes the swarm unusable and the M5 cost/quality comparison untakeable. This is a
second, independent argument for hosted-primary / local-fallback beyond the cost path.

### Also this session

- Application Control began blocking the **mypy binary** on the host too (it previously
  only blocked `tiktoken`). Added `make typecheck-docker` and `make check-docker` so the
  whole check suite runs in the container. `make check` stays for Linux and CI.
- `make` is now installed, so the documented interface works end to end. `make up` →
  `make check-docker` → `make smoke` all verified from a clean state.

### Status against the Definition of Done

| Gate | State |
|---|---|
| 1 — It runs | **Pass.** Clean `make up`, migrations, health, smoke. |
| 2 — It is correct | **Pass.** 7 tests, 0 skips, all invariants break-verified. |
| 3 — It is measured | **Pass for M0.** Cost per request captured and cross-checked in three places. No `bench/` target until M3 produces an accuracy score. |
| 4 — Someone else can use it | **Pass.** |
| 5 — It is recorded | **Pass.** |

**M0 is done.**

### Next

1. M1 — decide the RCAEval subset first (see `OPEN_QUESTIONS.md`). Leaning: one
   dataset, the OTel-Demo-derived one, for continuity with the live cluster.
2. Before writing any M2 tool, curl the API it wraps and confirm the response shape.
   See the Groq lesson above.

---

## 2026-10-15 — Reconciling the repo to plan v2

No feature work. Six weeks of uncommitted change were sitting in the tree in two
generations, and reading them surfaced two things that were wrong rather than merely stale.

### What broke

**1. `config.py` still defaulted to the dead model.** D-006 chose
`groq/openai/gpt-oss-120b` on 2026-08-30 and the fix was applied to `.env` and
`.env.example` — but never to `config.py`, whose default stayed
`groq/llama-3.3-70b-versatile`. Groq's API does not serve that model.

It worked only because `.env` is loaded and `.env` is gitignored. **A fresh clone got the
dead model.** Proven by removing `.env` and running preflight:

```
FAIL  primary   groq/llama-3.3-70b-versatile  (NOT listed by the provider)   exit=1
OK    primary   groq/openai/gpt-oss-120b      (listed by the provider)       exit=0
```

The general lesson, which is not "remember to update config": **a default that is always
overridden is never exercised.** The clean-clone path has to be run with local overrides
removed, or it is not the clean-clone path. That check is now in the verification list.

**2. The 2026-08-30 entry claimed all five gates pass. Gate 5 was not met.** Gate 5
requires "the `CLAUDE.md` checklist in the repo is up to date", and this repo had no
`CLAUDE.md` at all — so that box was unsatisfiable, not satisfied. Corrected by writing one,
which also fixes the underlying problem: nothing auto-loaded `CONSTRAINTS.md`,
`DECISIONS.md` or `ROLLBACK.md`. They were read only if someone remembered.

**3. The kfc spec-workflow was vendored and never used.** Surveyed before deciding whether
to run it. Every file still carried its 2026-07-31 download timestamp; `.claude/specs/` was
never created; nothing referenced it. It mandates Jest and TypeScript in a Python repo,
requires a mock strategy where `CONSTRAINTS.md` forbids mocking the datastore, marks tasks
done without running anything, and bans exactly the deploy and end-to-end tasks the
definition of done requires. Reverted (D-009).

### The v2 pivot, recorded

D-008 (2026-10-12) moved the finish line from diagnosis accuracy to **verified recovery**:
the agent executes an approved fix and an independent SLO probe confirms it, rolling back
otherwise. Plus a governed state ledger, enforcement via Kubernetes RBAC and a held-out
referee rather than prompts, and a cloud/GitOps milestone. Ten milestones to eleven,
~142 to ~166 hours. M0 unaffected; RCAEval demoted to the secondary score.

The structural reason it is better: **the oracle is not the agent.** Two hard signals —
injected cause, probe verdict — and no LLM judge anywhere in the primary metric.

### Committed

Eight commits, one logical change each: the config fix; the four collaboration documents;
preflight; prompt versioning on spans; the migration-runner `.down.sql` filter; plan v2;
`CLAUDE.md`; the kfc revert.

### Status

M0 remains done, now honestly: all five gates pass including Gate 5. The tree is clean.
No v2 code exists yet — `src/harness/`, `mcp/`, `chaos/`, `console/` and `deploy/` are all
still absent.

### Next

M1 — the ruler. Two decisions block it, both in `OPEN_QUESTIONS.md`: the RCAEval subset
(leaning: the OTel-Demo-derived one) and **the SLO thresholds for the recovery oracle**,
which are the most consequential numbers in v2 because they define the primary score.


---

## 2026-10-21 — M0 reopened: an audit found defects the tests could not see

M0 was recorded as done on 2026-08-30 and again on 2026-10-15. Reading the code against
the plan found that it was done in the sense its tests could see, and not in the sense a
caller would. Eleven commits fixed what could be fixed. This entry leads with what broke, as
the log always does, and then says plainly what is still open.

### What broke

Each was **reproduced before it was fixed**, with a failing test, and the test was then
**break-verified** (the invariant removed, the named test watched to fail, the code
restored).

**1. A retry after a model failure was silently discarded.** On a model failure the API
answered `503 + Retry-After` — a promise that trying again is worthwhile — and the retry then
found the alert row, read `ON CONFLICT DO NOTHING` as "already handled", and returned `200
deduplicated` with no investigation. The model was never asked. Log: `alert.stored` then
`alert.deduplicated`. The existing invariant test asserted only that the alert *survived*, so
the contract was broken while the suite was green. Fixed with a three-state alert
(`received → investigating → investigated`) and a lease (D-010).

**2. Idempotency only worked for senders that invent a UUID.** Real sources (Alertmanager)
send a `fingerprint` and `startsAt`, not our `run_id`, so every redelivery got a fresh
`uuid4` and opened a duplicate incident. The test passed because it supplied the one thing a
real sender never does. Identity is now `(source, fingerprint, starts_at)` (D-011).

**3. The database pool was the concurrency limit, not the model.** The handler held a
connection across the model call. With a pool of 10 and 25 concurrent alerts, the peak inside
the model call was **exactly 10**. Fixed by three short database phases around one call that
holds none (D-012).

**4. "Unknown cost" and "free" were the same number.** `_extract_cost` returned `0` on any
error. The reproducing test failed with `assert 0 is None`. Also: a failed call left no row
though `queries.py` said it must, and an empty completion was stored as a hypothesis
(reasoning models spend completion tokens thinking — 36 of 46 in a recorded call) (D-013).

**5. "Check the `model` field" never worked as a dead-primary check.** The Groq primary answers
`openai/gpt-oss-120b` to a request for `groq/openai/gpt-oss-120b`, so a healthy primary
differs from its own request by a prefix on every call. And the two answering paths report
the provider *differently* (found by calling the API, not assuming): Groq gives
`custom_llm_provider=None`, the Ollama fallback gives `"ollama"` and still names the dead
primary in `litellm_model_name`. `fallback_used` is now an explicit signal (D-014).

**6. Running the tests destroyed development data.** `make test-docker` pointed the suite at
the app's own database, and the `pool` fixture truncates. 25 fake-model rows were found in
`make fallback-rate`. The suite now refuses any database not named `test` or `*_test` (D-016).

**7. `make test-docker` did not work on this host at all.** Two recipe lines of the form
`@# comment` are run as commands where make has no shell (Windows). It died with
`CreateProcess ... failed` before running a test. Present since `554a4d2`, which recorded it as
verified; the suite had only ever been run by calling pytest in the container directly. Fixed
(`d5d7f77`).

**8. `uv.lock` never governed the build — and I said it did.** I committed it on 2026-08-29
with a message claiming reproducible builds. The Dockerfile never copied it. (D-017.)

**9. A break-verification found a gap in my own tests.** Removing the provider signal from
`_fallback_used` left all 30 tests green. That meant the signal was untested, not unneeded; a
test for the one case only it can detect was added and the break then failed it. Worth keeping
in mind: a surviving break is a finding about the *test*.

Also: three smaller hazards fixed in D-017 (non-root, loopback ports, no dev tools in the
shipped image), and a preflight `--strict` mode (D-015).

### Superseding earlier entries

CONSTRAINTS #14 forbids editing history, so these are corrections by addition:

- **2026-10-15, "Proven by removing `.env` and running preflight: FAIL … NOT listed"** — cannot
  be what a keyless run produces. With no API key preflight returns SKIP and exits 0; a test now
  pins that, and it was reproduced for real (`GROQ_API_KEY=` → `SKIP`, exit 0). The `FAIL`
  output must have come from a run where a key was present or from different code; I have not
  established which, and the entry gives no way to tell. The
  *finding* in that entry (a default that is always overridden is never exercised) stands; the
  *evidence* given for it does not.
- **2026-08-30 and 2026-10-15, "7 tests" / "all five gates pass"** — true of the tests that
  existed. Items 1–4 above were not covered by any of them. See the status table below.
- **README / CLAUDE.md, "check the `model` field"** — see item 5. It is replaced by
  `sentinel.fallback_used` and `make fallback-rate`.

### Verification

| Check | Result |
|---|---|
| `make check-docker` (lint, `mypy --strict`, preflight, tests) | **passes**, as documented |
| Tests | **7 → 53**, 0 skipped, run in a database that is not the dev one |
| Down-migrations | all four **executed** and shown to restore the schema exactly |
| Live request, real stack | `openai/gpt-oss-120b`, 141 µ$, `cost_source=litellm`, `finish_reason=stop`; repeat delivery deduplicated |
| Image | non-root (uid 10001); runtime image has no pytest/mypy/ruff/tests; stale lock fails the build |

### Status against the Definition of Done

| Gate | State |
|---|---|
| 1 — It runs | **Pass.** `make up`, `make check-docker`, `make test-docker` all verified this session. `make test-docker` was previously broken on this host. |
| 2 — It is correct | **Pass, with a changed meaning.** 53 tests, 0 skips; every SPEC invariant now has a test, each break-verified. Previously invariants 4 and 5 had none. |
| 3 — It is measured | **Pass for M0.** Cost cross-checked live; unknown cost now distinguished from free. |
| 4 — Someone else can use it | **Not yet.** README, EXPLAIN-M0 and several docs still describe the old behaviour. Docs phase pending. |
| 5 — It is recorded | **Not yet.** Milestone numbers in ROLLBACK/DECISIONS/OPEN_QUESTIONS are stale after the v2 renumber. Docs phase pending. |

**M0 is reopened until gates 4 and 5 pass.** The code is in better shape than the docs.

### Not fixed, and why (read before starting M1)

- **The route is still synchronous.** It answers with the hypothesis, which cannot survive M6
  (a durable incident may wait hours for approval). The response contract will change to
  "accepted". The `api.py` docstring now says so.
- **"Alert" and "incident" are one id.** Several alerts usually fire for one incident.
  Revisit at M3 (D-011).
- **Alertmanager's grouped webhook body is not accepted.** That is an adapter; its real shape
  must be confirmed against a live Alertmanager first (CONSTRAINTS #2). Belongs with M1.
- **`SPEC.md` needs one added line** — *model failure then retry → the retry is investigated,
  not deduplicated*. It is "never edited by a coding agent", so it is untouched. **A human must
  add it.**
- **No alert on the fallback rate.** The signal exists and `make fallback-rate` reads it; a
  person has to look. Alerting belongs with M9.
- **One test fixture is synthetic**, not recorded (a dated model name from a cross-provider
  fallback; no OpenAI key was available). `tests/recorded.py` labels it.
- **Actual hours were not tracked,** so the plan's effort estimates still have no feedback.
  Start recording them at M1.
- **22 commits are unpushed.** Origin is still at the August history.

### Commits

`14153c9` retry · `24ce7aa` identity · `30c61fd` pool · `d44b7fa` cost · `884b0c9` fallback ·
`83314e7` strict preflight · `a95586a` test-database guard · `bdccb6d` invariants 4–5 ·
`1468bba` migration round-trips · `d5d7f77` make test-docker · `32a9a3e` image hygiene.

---

## 2026-10-21 — Docs made true, and the plan amended to v2.1

The previous entry left DoD gates 4 and 5 open: the code had been fixed, the docs still
described the old system, and the v2 plan still specified a primary score its own faults
could not measure. This session is documentation and a plan version. No production code
changed. `make check-docker` was last verified in the Phase 0 session (53 tests).

### What was wrong in the docs (Phase 1)

- Milestone numbers written against v1 (audit log at M8, routing "at M8") after v2
  inserted a cloud milestone. Superseded as D-018, not rewritten in place.
- `CLAUDE.md` and `CONSTRAINTS.md` required `../agentic-program/docs/`, which is not in
  this repository. Copied to `docs/inherited/` (D-019).
- `CLAUDE.md` claimed M0 done, "check the `model` field", and an import rule for a
  `src/harness/` that does not exist.
- `README.md` and `docs/EXPLAIN-M0.md` described `uuid4` idempotency, `make check`,
  `make dev` (no such target), and a pipeline that held no claim/lease.
- `OPEN_QUESTIONS.md` leaned on an "OTel-Demo-derived RCAEval subset" that does not
  exist, and still named `llama-3.3-70b-versatile` as the current default.
- `docs/building-sentinel.html` was still v1. Removed; v1 lives at `docs/PLAN-v1.md`.
- `.claude/` was untracked local spec-workflow scaffolding. Gitignored.

The preflight discrepancy in the 2026-10-15 entry (FAIL vs SKIP) was already reproduced
in the previous entry: a keyless run returns SKIP and exits 0. Nothing further to correct.

### What changed in the plan (Phase 2)

v2 is frozen at `docs/PLAN-v2.md`. `docs/PLAN.md` is now v2.1 (D-020):

- Primary score is attributable recovery on flagd / bad-deploy faults, minus no-op,
  beside a non-LLM baseline. Chaos Mesh faults are not scored recoveries; the agent
  must not delete injector resources.
- RCAEval is RE2-OB + RE3-OB. Confirm the manifest first. Replay adapter is in the M1
  budget. RE1 is out of scope.
- Leakage test and a separate `ground_truth` role.
- Statistics: n ≥ 20 before quoting a rate; Wilson intervals; dev/test split at M3;
  flake-tolerant CI.
- Audit log and injection suite move to M6, ahead of write access.
- Temporal owns incident control flow. Write tools are four declarative verbs.
- State ledger, standing approvals, referee, and harness extraction deferred until
  after M10.
- Effort: remaining ~164 hrs, labelled as a forecast. `docs/HOURS.md` starts at M1.

The two questions the audit left open are answered in D-020, because the remediation
plan specified the answers: widen the four-verb set; keep referee and ledger out of
the first release.

### Status against the Definition of Done (M0)

| Gate | State |
|---|---|
| 1 — It runs | **Pass.** Last verified in the Phase 0 session. |
| 2 — It is correct | **Pass.** 53 tests, each new invariant break-verified in Phase 0. |
| 3 — It is measured | **Pass for M0.** |
| 4 — Someone else can use it | **Pass.** README, EXPLAIN-M0, CLAUDE.md and the inherited conventions now describe the system that exists. |
| 5 — It is recorded | **Pass.** D-018–D-020, OPEN_QUESTIONS corrections, PLAN v2.1, this entry. |

**M0 can close** once a human adds the retry line to `SPEC.md`. That file is never
edited by a coding agent.

### Still true from the previous entry

The route is still synchronous. Alert and incident are still one id. Alertmanager's
grouped webhook is still not accepted. There is still no alert on fallback rate. Hours
for M0 were still not tracked. Commits are still unpushed.

---

## 2026-10-27 — M1 cluster bootstrap, verified on k3d-sentinel

First M1 slice: k3d cluster `sentinel` + Helm chart `open-telemetry/opentelemetry-demo`
0.42.6 in namespace `otel-demo`. Helm release status **deployed**. Store and Flagd-ui
both 200 on the forwarded proxy. Eighteen flag names recorded in `OPEN_QUESTIONS.md`
from the live configmap, matched against the UI HTML.

### What broke

**1. Native exit codes do not throw in PowerShell.** `$ErrorActionPreference = "Stop"`
does not stop `k3d` / `helm` / `kubectl`. The first `k3d cluster create` hit a 180s
deadline pulling `rancher/k3s:v1.35.5-k3s1`, k3d rolled the cluster back, and the
script kept going. Helm then installed the demo onto the current context,
`docker-desktop` — a 120-day-old Docker Desktop Kubernetes cluster, not the shop.
Uninstalled; namespace stuck Terminating until it finally dropped. `chaos/up.ps1` now
checks `$LASTEXITCODE` after every native call and refuses to helm unless
`kubectl config current-context` is `k3d-sentinel`.

**2. `host.docker.internal` is the wrong API address on this host.** k3d's default
kubeconfig server is `https://host.docker.internal:<port>`. Here that name resolves to
`192.168.86.137`, which does not accept the mapped API port (Windows firewall).
`https://127.0.0.1:6550` returns `/readyz` immediately. `chaos/k3d.yaml` now binds
`kubeAPI` to `127.0.0.1:6550`; the script rewrites any leftover
`host.docker.internal` server URL to loopback and waits for `/readyz` before helm.

**3. k3s kubelet default `registryPullQPS` is 5.** The demo starts ~30 pods at once.
Many landed in `ImagePullBackOff` with `pull QPS exceeded` (ghcr.io, docker.io, quay).
Helm `--wait --timeout 20m` expired with grafana still pulling. Images were already
in containerd minutes later; kubelet had backed off. Recovered with sequential
`crictl pull` inside `k3d-sentinel-server-0`, then a grafana pod delete, then
`helm upgrade --wait`. Timeout is now 40m. `chaos/k3d.yaml` raises kubelet
`registry-qps=20` / `registry-burst=40` for the *next* create; those extraArgs were
not on the cluster this session used.

### Status

Cluster bootstrap is verified. Chaos Mesh, the SLO oracle, control arms, `ground_truth`,
leakage, and RCAEval are not in this slice. M1's gate is not met.

---

## 2026-11-04 — Reviewing the M1 cluster PR

Re-verified the open PR a week after it was written, on a cold machine. The cluster
survived: k3d `sentinel` came back after a Docker Desktop restart, all 29 demo pods
reached Running, helm release `otel-demo` 0.42.6 still **deployed**, store and Flagd-ui
both 200. All eighteen flag names and their `off` defaults match what was recorded.

### What broke

**4. Starting Docker Desktop silently repoints kubectl at `docker-desktop`.** Observed
directly: `kubectl config current-context` was `k3d-sentinel` before Docker Desktop was
launched and `docker-desktop` after. Nothing in the repo did this.

This is the same hazard as failure 1 above, from a different direction, and it fires on
every Docker Desktop start — which on this host is every session, because Docker is
usually not running. `chaos/up.ps1` already refuses to helm onto the wrong context, so
the install path was safe. **`make shop-forward` was not**: it ran a bare `kubectl`
against whatever the current context happened to be.

Verified both ways, with the hostile context left in place:

```
kubectl config current-context                 -> docker-desktop
kubectl --namespace otel-demo port-forward ... -> Error: namespaces "otel-demo" not found
make shop-forward (--context k3d-sentinel)     -> 200 on / and /feature/
```

The fix is to name the context rather than guard it: a `KUBE_CONTEXT` variable that every
cluster target passes to `kubectl`. A guard can only reject a wrong context after
something has already selected it; naming it cannot be wrong. Later M1 work adds more
kubectl calls, and each one would otherwise inherit this.

**5. `paymentFailure`'s `90%` variant is 0.95.** Found while confirming the flag table
against the live configmap. `cartFailure`'s `90%` is 0.9, so this is an upstream mislabel,
not a convention. The injector must record the variant's *value* in `ground_truth`, not
its name, or the label is wrong by five points — the exact class of error M1 exists to
prevent. Recorded in `OPEN_QUESTIONS.md`.

### Closed 2026-11-18: the fresh-create path now verified

The first attempt failed for an unrelated reason worth recording. Docker Desktop stopped
while the rebuild ran in the background, and `docker pull` then failed with
`error getting credentials ... A specified logon session does not exist`, because
`credsStore` is `desktop` and the helper needs a running Docker. The pre-pull step is the
first native call in `chaos/up.ps1`, so the whole create aborted there. Nothing to fix in
the repo; Docker must be up and stay up for the duration.

A second, honest mistake of mine: I backgrounded the run as
`make cluster-up > log 2>&1; echo EXIT=$?; tail -20 log`, so the harness saw `tail`'s exit
status, not make's, and reported success for a run that had failed. **When a background
command's exit code matters, it must be the last thing the shell runs.**

Re-run with Docker up: **the cold create works.** Cluster created, chart installed, helm
revision 1 `deployed`, 30/30 pods Running in about five minutes, and **zero**
`pull QPS exceeded` or `ImagePullBackOff` in the log. The kubelet `registry-qps=20` /
`registry-burst=40` extraArgs do what failure 3 said they would. This was a genuinely cold
create: the previous cluster was deleted, so the node's containerd image cache went with
it. Five minutes rather than the 30-40 estimated, because the host Docker cache still held
the layers.

D-022's unverified clause is now closed.

### Still unverified

~~**The fresh-create path has never been run.**~~ Closed above, 2026-11-18. `chaos/k3d.yaml`'s kubelet `registry-qps` /
`registry-burst` args are the fix for failure 3, and the cluster in use predates them, as
D-022 says plainly. So the most load-bearing line in that file is unexercised — the same
shape as the dead model default that survived six weeks because `.env` always overrode it.
Closing it means deleting a working cluster and rebuilding from cold registries. Worth
doing before M1's gate is claimed.

### Status

53 tests pass, `mypy --strict` clean, preflight OK on both models. M1's gate is still not
met.

---

## 2026-10-21 — M0 closed; M1 started

Pushed `main` to origin (`8eada3b..e5ce945`). M0 is recorded done: walking skeleton,
audit defects fixed, docs and plan v2.1. DoD gates 1–5 passed in the previous two
entries; this entry is the close, not a re-verification of the suite.

`SPEC.md` still lacks the retry failure-scenario line. It is never edited by a coding
agent; the gap is named in `HANDOVER.md`. M1 does not depend on that line.

M1 begins this session. Hours in `docs/HOURS.md`.

---

## 2026-11-23 — PR #1 merged; the probe has no route out of the failure domain

### What broke

**1. The bootstrap cannot satisfy D-023's probe placement, and nothing caught it.**
`chaos/k3d.yaml` declares `servers: 1`, `agents: 0` and **no `ports:` section at all**.
The only host-to-cluster mapping in the whole file is `kubeAPI` on `127.0.0.1:6550`.
So the only way for a host process to reach the demo is `make shop-forward`, which is
`kubectl port-forward` — and that proxies **through the API server**.

D-023 moved the recovery oracle outside the system under test's failure domain, and
`docs/PLAN.md` M1 states it twice. A probe that reaches the app through the apiserver is
inside it: an apiserver, etcd or control-plane fault turns the probe red *independently of
the injected fault*, which is exactly the false positive D-023 exists to prevent. Worse,
it breaks the **no-op arm** hardest — the arm where nobody intervenes is the arm whose
reading simply disappears, and a missing reading there silently corrupts
`attributable = recovery(agent) - recovery(no-op)`.

The cluster PR was reviewed twice (2026-11-04 and the explainer pass) and merged without
anyone noticing that the plan's probe requirement had no implementation. The requirement
was written in prose in the plan and in no test, so nothing failed.

**Not yet fixed.** The options are in `OPEN_QUESTIONS.md`. The probe is blocked on it;
do not write the probe against `kubectl port-forward` and plan to "fix the route later",
because every recovery number measured through the apiserver would have to be thrown away.

**2. `opensearch-0` is OOMKilled in a loop on this host.** Exit 137, `restarts=2` and
climbing, while the node reports `MemoryPressure=False`, `DiskPressure=False` — so this is
the container's own memory limit in chart 0.42.6, not host pressure. The last log lines
before each kill are ordinary index-mapping work, so it dies doing normal startup indexing
rather than on a specific query.

It is not on the checkout path, so it does not block the oracle. It matters for two other
reasons: the log backend is where M2's diagnosis tools will read from, and a component that
restarts on its own schedule is a standing source of the independent-red false positive
above. Decide at M2 whether to raise its limit or disable it in the values file; record the
decision either way, because a silently-disabled log backend would make M4's retrieval
leakage test look cleaner than it is.

### What else happened

PR #1 merged at `3e253ed`. `main` now carries the bootstrap, the eighteen-flag record and
D-023 through D-026. The three design-doc commits were split off the PR first so it stayed
reviewable as one thing; `backup/pre-split-20261122` holds the pre-split tip.

**The cluster was stopped, not gone.** After a Docker Desktop restart `k3d cluster list`
showed `sentinel` at `0/1` servers and every `kubectl` call failed with
`connectex: No connection could be made`. `k3d cluster start sentinel` brought it back in
~26 s with the helm release intact (`otel-demo` revision 1, chart 0.42.6, app 3.1.0). Three
pods — `accounting`, `checkout`, `fraud-detection`, all Kafka consumers — sat in `Unknown`
for about a minute and then recovered without intervention. Do not delete them on sight;
wait a minute first. Also note `k3d` and `helm` are **not on PATH**; they live in
`%LOCALAPPDATA%\sentinel-tools`, and `chaos/up.ps1` says so.

The node runs k3s **v1.35.5+k3s1**, which confirms the assumption D-023 made:
`ValidatingAdmissionPolicy` is GA here, so the enforcement design of §2 is available.

**SRE-Marathon was read properly** (D-025 made this an M1 prerequisite). Findings that
change our design are in `OPEN_QUESTIONS.md`; the short version is that its instrument is
a traffic-weighted degradation integral over ~6 *simultaneous* faults with 120 s
resolution, measured from the app's entry point with the load generator **on**, whereas
ours is a binary verdict on one isolated fault with the load generator **off**. The two
numbers are not comparable the way D-025 assumed, which is better news than it sounds.

---

## 2026-11-23 (later) — the route is built and verified; the demo baseline is not a ruler yet

### What was built, and what was actually run

The probe route from the previous entry is **fixed and verified end to end**:

```
host:127.0.0.1:18080 -> k3d serverlb -> traefik -> frontend-proxy -> the demo
```

- `k3d cluster edit sentinel --port-add` mapped the host port. The cluster, the node and
  the helm release survived; only the serverlb container was recreated.
- `chaos/probe-ingress.yaml` routes `/` to `frontend-proxy`.
- `chaos/probe-canary.yaml` is the oracle's **self-check target**: a pinned
  `traefik/whoami:v1.10.4` in its own namespace `sentinel-probe`, reachable at
  `/__sentinel_canary__`, with 8Mi requested so it can never be a cause of the node
  pressure it exists to detect.
- `chaos/probe_check.py` implements D-026's three-valued verdict over N samples with a
  tolerated-failure count. Standard library only, deliberately: the thing that measures
  the system under test should not share a dependency tree with it.
- `make probe-route` and `make probe-check`.

**Verified by running, not by reading** (CONSTRAINTS #1). All three verdicts were forced:

| Condition | Canary | Store | Verdict | Exit |
|---|---|---|---|---|
| Healthy | 12/12 | 12/12 | `SUCCESSFUL` | 0 |
| `frontend-proxy` scaled to 0 | 3/3 | 0/3 (HTTP 503) | `FAILED` | 1 |
| Base URL pointed at a dead port | 0/3 | 0/3 | `INCONCLUSIVE` | 2 |

The middle row is the one that matters and it is the break-verification of the design:
with the store genuinely down the canary still answered 3/3, which is what lets the oracle
say "the system is broken" instead of "I cannot see". `frontend-proxy` was scaled back to 1
and the route re-verified `SUCCESSFUL` afterwards. A `file://` base URL is refused rather
than reported as healthy, because that is the one lie a probe must never tell.

Store latency through the new route: median **8-17 ms**, max 36 ms. Canary 4-11 ms.

### What broke — the demo is red for its own reasons, and that blocks scoring

This is the important half of the entry. **`GET /api/products` returned 0 successes out of
12 samples, every one a 10-second timeout, with every flagd flag still `off`.** Nothing was
injected. The cause is upstream of the route and the route is not implicated: `/` and the
canary were 12/12 in the same minute.

What is actually wrong with this install:

1. **The `flagd` pod steadily burns ~3.8 CPU cores at idle** (3824m across three readings
   five seconds apart; it briefly read 5390m, which was the node's entire load). Its own
   logs are clean — startup lines only, no errors. **flagd is the mechanism the fault
   injector drives**, so a pathological flagd is not a cosmetic problem: it is the
   instrument. The `flagd` container's memory limit is 75Mi while the pod reports 222Mi
   across its two containers, so the burn may belong to the `flagd-ui` sidecar rather than
   flagd itself. **Not yet isolated. Find out which container before touching anything.**
2. **The demo's load generator is RUNNING** (`load-generator`, 90m CPU, 513Mi).
   `docs/PLAN.md` M1 states: *"The demo's own load generator is **off**, so the probe's
   traffic is the only traffic."* It is not off. Every latency and error-rate number
   measured on this cluster so far includes someone else's traffic, and the plan's
   assumption has never held on this host.
3. **The OpenTelemetry collector is refusing data.** `product-catalog`'s logs are wall-to-wall
   `exporter export timeout: ... data refused due to high memory usage` and
   `DeadlineExceeded`. An app whose telemetry export blocks is an app whose request handling
   blocks, which is the most likely proximate cause of the `/api/products` timeouts.
4. **`opensearch-0` is still OOMKilled in a loop** (exit 137, 5 restarts), as recorded in the
   previous entry. Top memory consumers: opensearch 1061Mi, grafana 625Mi, kafka 577Mi,
   load-generator 513Mi.
5. Most demo pods restarted 2-8 times at cluster start. `product-catalog` 5, `grafana` 8,
   `flagd` 5, `otel-collector-agent` 6, all with `lastTerminated=Unknown exit=255` — the
   signature of the cluster being stopped underneath them, not of a crash loop.

**The conclusion, and it is an M1 blocker nobody wrote down:** you cannot measure recovery
attributable to an agent on a system that is red for its own reasons. A probe is only a
ruler if the thing it measures is quiet when nothing is injected. Right now one scored
endpoint is at a 100% failure rate with zero faults injected, so the false positive D-023
warned about in theory is **present in practice, today, before any agent exists.**

Stabilising the baseline is therefore M1's first task, ahead of the injector and ahead of
the SLO thresholds, and it needs its own gate: *with nothing injected, the oracle returns
`SUCCESSFUL` for N consecutive runs across all intended scored endpoints.* That gate does
not exist in `docs/PLAN.md` and should.

Do **not** set the SLO thresholds or measure a recovery deadline against the current
install. Numbers taken now would encode this install's sickness as the baseline, which is
the quiet way a whole evaluation becomes worthless.

### Smaller things worth not rediscovering

- `k3d cluster edit --port-add` binds `0.0.0.0` unless the mapping names an interface.
  `chaos/k3d.yaml` now declares `127.0.0.1:18080:80`, matching the loopback binding already
  used for `kubeAPI`, so a fresh `make cluster-up` is correct. **The live cluster's LB still
  binds `0.0.0.0:18080` until the next cluster recreate** — k3d has no `--port-remove`.
  The demo store is therefore reachable from the LAN on this host right now.
- An Ingress with `path: /` and `pathType: Prefix` catches *everything*, so a 404 from it
  proves the backend is alive rather than that traefik is. That is why the canary needs a
  more specific path and its own backend; the first attempt at a "liveness check" was
  measuring the demo and would have reported a dead probe path as a healthy one.
- `make` on this host does not get a shell that can write to `/dev/null`, so
  `curl -o /dev/null` inside a recipe fails with `curl: (23)`. The existing `smoke` target
  sidesteps this by piping to python. `probe-check` now calls a python module instead,
  which is better anyway.
- Ruff's `S310` fires on **both** `urllib.request.Request` and `urlopen`, not just the open.

---

## 2026-11-23 (later still) — the flagd CPU burn has a cause and a one-line fix

### What broke, and what it actually was

The previous entry recorded `flagd` burning ~3.8 CPU cores at idle and said **"Not yet
isolated. Find out which container before touching anything."** Done, and the answer makes
the earlier entry's framing wrong in a useful way.

**It is the `flagd` container, not the `flagd-ui` sidecar.** Per-container readings:
`flagd` 3451m then 2544m, `flagd-ui` 3m both times, on 38–45Mi of memory. So it burns three
cores on forty megabytes.

**The cause is the cluster stop/start, and the signal is in flagd's own logs** — which the
previous entry called "clean" because it read the *startup* lines and not the current tail:

```
timeout waiting for SETTINGS frames from 10.42.0.79:33268
timeout waiting for SETTINGS frames from 10.42.0.90:40198
```

SETTINGS frames are the HTTP/2 handshake. Clients open TCP to flagd and never finish the
handshake, so flagd spins on accept-and-time-out while every service that evaluates a flag
blocks. That is the whole chain to the symptom: `product-catalog` logged
`context deadline exceeded`, and `GET /api/products` was **0/12 at a 10 s timeout with every
flag still `off`**.

**Two hypotheses tested and rejected before the right one:**

1. *The load generator is driving it.* Scaled `load-generator` to 0 and waited 60 s.
   `flagd` went **up** (2544m to 3173m), `fraud-detection` barely moved (3740m to 3453m),
   and node CPU **rose** to 10077m / 62%. Refuted. Worth recording because it is the
   intuitive answer and it is wrong.
2. *The OTel collector's memory pressure is the root cause.* The collector had settled by
   then — 30m CPU, 229Mi, no recent `memory_limiter` or `refused` lines. The
   `data refused due to high memory usage` messages were startup-transient. The collector
   was a symptom of the CPU saturation, not its cause.

**The fix is `kubectl rollout restart` on flagd and the services blocked behind it:**

```bash
kubectl -n otel-demo rollout restart deploy/flagd deploy/product-catalog deploy/fraud-detection
```

| | before | after |
|---|---|---|
| node CPU | 10077m (62%) | **295m (1%)** |
| `flagd` | 3173m | off the top five |
| `fraud-detection` | 3453m | off the top five |
| `GET /api/products` | **0/12** (10 s timeouts) | **8/8 × HTTP 200** |

A 34x drop in node CPU and a dead endpoint restored. **So the demo baseline *is* a viable
ruler** — the previous entry's conclusion that it is not was true of the cluster as it
stood and wrong as a property of the install.

**The operational rule this produces, and it belongs in the runbook:** after any
`k3d cluster stop`/`start`, the demo's HTTP/2 connections to flagd do not recover on their
own. Restart flagd and its consumers, then confirm `/api/products` returns 200 **before
measuring anything**. Pods showing `Running` and a `Ready` node are not sufficient evidence
that this demo works; neither is `GET /` , which was 12/12 in the same minute that
`/api/products` was 0/12.

**Still unexplained and worth an hour later:** why the handshakes fail at all after a
restart rather than being retried successfully, and whether a `flagd` readiness probe that
actually exercises a flag evaluation would have caught it. A pod that is `Ready` while
unable to serve its only purpose is a gap in the chart, and the injector depends on this
component.

**Unchanged from the previous entry:** `opensearch-0` still OOMKills against its own
container limit (1063Mi), and the demo's **load generator remains scaled to 0**, which is
what `docs/PLAN.md` M1 requires and which `chaos/up.ps1` never implemented — it passes no
helm values at all, so the chart default left it on. The deployment is at 0 replicas on the
live cluster now; a fresh `make cluster-up` will bring it back until `up.ps1` sets it.

### What was built on top

The explainer pass required by rule 11 found seven real defects in the first draft of the
route, all fixed before merge and all listed in **D-028**. The two that mattered: the canary
asserted nothing about its response body, so a routing change could have let it answer
`200` *from the demo* and vouch for a path it never tested; and the two targets were sampled
one after the other, so a hard-down store was graded against canary evidence up to two
minutes stale. Both would have resurrected exactly the false reading the canary exists to
prevent, and both were invisible in all three verified cases because each was a steady
state. Sampling is now interleaved and the canary requires `Hostname:` in its body.

`chaos/` is now inside `ruff` and `mypy --strict`, which it was not. `tests/test_probe_check.py`
has 33 tests; the named invariant **a probe that cannot see must never return `FAILED`** was
break-verified per CONSTRAINTS #5 — precedence disabled, `test_invariant_blind_probe_never_returns_failed`
failed, restored, green.


---

## 2026-11-24 — Five bugs in the rig, four of them in things that had never been re-run

Asked to inspect, fix, test and soak. The three known open items turned out to have two
more behind them, and both of those were in **the gates themselves**.

### What broke

**1. `make typecheck-docker` had never typechecked `chaos/`.** It failed outright:
`mypy: error: Cannot read file 'chaos': No such file or directory`. `chaos/` is in
`pyproject.toml`'s mypy `files`, but it was neither `COPY`d into the dev image nor mounted
by `docker-compose.yml`, so the gate could not see it. The previous session reported this
gate green. **It was not green; it was broken, and a broken gate reports nothing.** Fixed
with `COPY chaos ./chaos` in the **dev stage only** (operational tooling must not ship in
`runtime`) and a `./chaos:/app/chaos` mount. Now reads 13 files and passes.

Same class of gap one layer out: `ruff format --check` covered only `src tests`, so
`chaos/` formatting was ungated even after the explainer pass widened `ruff check` and
`mypy`. Widened; one file needed reformatting.

**2. `chaos/up.ps1` was not idempotent and had never been run twice.** Re-running it
stopped at the context guard: `kubectl context is 'docker-desktop', expected
'k3d-sentinel'`. Cause: `k3d kubeconfig merge $cluster --kubeconfig-switch-context`
without `--kubeconfig-merge-default` writes to k3d's **own**
`~/.config/k3d/kubeconfig-sentinel.yaml` and switches the context *in that file*, leaving
the default kubeconfig untouched. `k3d cluster create` merges and switches by itself,
which is why only a re-run could expose it. Confirmed against `k3d kubeconfig merge
--help` rather than docs. This is also why the load-generator values bug survived: nobody
could re-run the installer.

**3. flagd has no CPU limit.** The chart ships `resources.limits.memory: 75Mi` and no cpu
limit at all. That is the missing half of yesterday's root cause: the `SETTINGS`-frame
spin could take ~3 cores because nothing stopped it. Now `cpu: 500m`.

**4. flagd-ui ships a hardcoded `SECRET_KEY_BASE` in the public chart**, and is an
unauthenticated writer to our fault ground truth whose writes the apiserver audit log can
never see. Removed. See **D-030**.

**5. `opensearch-0` OOMKills were current, not historical** — 5 restarts, most recent
`2026-11-24T07:32:28Z`. Limit raised `1100Mi` → `2Gi`, heap deliberately unchanged.

### What the flag experiment settled

Both flagd containers are **distroless** — no `/bin/sh`, no `ls`. So `kubectl exec` cannot
write the flag file, which closed the obvious injector path and forced the question of how
a fault gets injected at all. Measured, with `adFailure` (evaluates `STATIC`, no targeting
rules to confuse the reading):

| Step | Result |
|---|---|
| ConfigMap patched to `on`, read back to confirm the write landed | flagd still served `off` **75 s later** |
| `rollout restart deploy/flagd` | new pod's `init-config` log shows `'on'`; OFREP serves `on` |
| revert to `off` + restart | `off` at both levels |

The ConfigMap edit *never* propagates on its own: flagd reads an emptyDir copy that the
`init-config` initContainer makes at pod start. So the injector is ConfigMap + restart
(**D-030**) — declarative and apiserver-auditable, at the price that **the injector's own
mechanism triggers the flagd pathology on every injection.** That is why the CPU limit is
a requirement and not a nicety.

Useful by-product: `POST /ofrep/v1/evaluate/flags` returns every flag in one call, which
is an authoritative ground-truth reader that cannot write. It is now `make flags`.

### Two mistakes of my own, worth recording

**The first flag experiment was wrong twice over** and I nearly believed it. `kubectl
port-forward` binds to a *pod*, so the restart killed the forward and the post-restart
read failed with `RemoteDisconnected` — which looks exactly like "flagd is broken". And I
read the init log from `.items[0]`, which during a rollout is whichever pod sorts first,
not the new one; it reported `'off'` after I had patched `'on'`. Both artefacts of the
harness, neither of flagd. Re-run with a fresh forward per read and the running pod
selected by phase and creation time, the result was unambiguous. **A measurement rig's own
instruments fail the same way the thing it measures does** — which is the entire argument
for the oracle's canary, met again from the other side.

**`chaos/flags.py` sorted dicts** with no key. `sorted()` on dicts raises `TypeError`;
caught before the gates, but ruff and mypy both passed it.

### Verified by running

- `helm template` diffed against a default render **before** touching the cluster: both
  load-generator objects gone, flagd one container, no `SECRET_KEY_BASE`, `cpu: 500m`,
  opensearch `2Gi`.
- Applied to the live cluster via the patched `up.ps1`, then re-read from running objects.
  `frontend-proxy` stayed healthy with **both** removed upstreams: `/` 200,
  `/api/products` 200, canary 200, `/feature/` **503**. The risk that envoy would refuse
  to start without them was unfounded — now tested, not assumed.
- Cluster recreated to fix the LAN binding. `docker port` went from
  `0.0.0.0:18080` + `[::]:18080` to a single `127.0.0.1:18080`; `netstat` shows one
  loopback listener where there were three; the LAN and tailnet addresses now refuse.
  **The exposure was worse than recorded** — `/feature/` answered 200 on the Tailscale
  address too, so it was the tailnet and not just the local subnet.
- `make flags` on the fresh install: 18 flags, **all off** — the quiet baseline.
- Gates: `ruff check` and `ruff format --check` clean over `src tests chaos`;
  `mypy --strict` **14 files**; `make check-docker` green end to end — preflight OK on
  both models, **86 tests pass**.

### The soak, and the one result that changed a conclusion

Promoted the throwaway soak script into `chaos/soak.py` + `make soak`, because evidence
that lives in a temp directory is not evidence anyone can re-run. It is the quiet-baseline
gate `docs/PLAN.md` M1 asks for, and it exits non-zero unless **every** tick is
`SUCCESSFUL`. **Break-verified:** `frontend-proxy` scaled to 0 → `FAIL (0/2 SUCCESSFUL)`,
exit 1, `/api/products 503`; restored and green again.

35 ticks over 36 minutes on the fresh cluster:

| Watched | Result |
|---|---|
| oracle verdict | **SUCCESSFUL 35/35** |
| `/api/products` | **200 × 35** |
| LB binding | `127.0.0.1:18080` × 35 |
| opensearch restarts | 0 → 0 |
| namespace restarts | 3 → 3 (unchanged) |
| flagd cpu | 1m on 34 ticks, 4m on one — against its new 500m limit |
| node cpu | min 265m, median 285m, max 1163m |

All three verdicts were then re-forced on this cluster: healthy `SUCCESSFUL`;
`frontend-proxy` at 0 gives canary 3/3 + store 0/3 `FAILED` (HTTP 503); a dead port gives
`INCONCLUSIVE`. The canary still separates the two.

**The conclusion that changed: the opensearch fix is a postponement, not a fix.** RSS went
1249Mi → 1284Mi, a steady **+64Mi/hour**, with 764Mi of headroom left — about **12 hours**
to 2Gi, against an old kill cadence of roughly one a day. Two things follow. The raise was
*necessary* and not precautionary, because RSS is already above the old 1100Mi limit, which
is precisely why it was being killed. And "no restarts in 36 minutes" is worthless as proof
of a fix for a daily failure; `soak.py` now prints the trend and the words **NOT FIXED,
POSTPONED** rather than letting a green run imply more than it shows.

Two bugs in my own soak harness, both caught before the numbers were believed:
`/api/products` summarised as `200=0` while every row read 200 (stringified keys counted
against int values), and an MSYS-style `/c/Users/...` path that bash accepts and Python on
Windows does not, which killed the first run at tick 1.
