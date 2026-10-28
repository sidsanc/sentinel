# Decisions

Why things are the way they are — and **who decided**.

Code shows what changed. This shows why. Newest first.

## The attribution rule

Every entry names the agent or person that made the call, and whether it was **verified**
or merely **written**. This is not bookkeeping for its own sake: a change made by one
agent, committed without verification, and inherited by another agent as fact is exactly
how the wrong model shipped on 2026-08-30. See D-006.

Format:

```
## D-00N — Title
**Decided by:** <model / agent / person>   **Date:** YYYY-MM-DD
**Verified by:** <how it was proven, or NOT VERIFIED>
**Status:** active | superseded by D-00X
```

---

## D-022 — Pin the OpenTelemetry demo Helm chart; confirm flags live
**Decided by:** Claude Sonnet 5.5 (Cursor), starting M1
**Date:** 2026-10-27
**Verified by:** `helm search repo open-telemetry/opentelemetry-demo --versions` on this
host returned chart **0.42.6** / app **3.1.0** as the current latest. Cluster path
verified 2026-10-27 by Grok 4.6 (Cursor): `make cluster-up` left helm release
`otel-demo` **deployed** on context `k3d-sentinel` (API `https://127.0.0.1:6550`);
`GET /` and `GET /feature/` on the forwarded shop returned 200; flag names were read
from configmap `flagd-config` and the Flagd-ui HTML and recorded in
`OPEN_QUESTIONS.md`. The kubelet `registry-qps` extraArgs in `chaos/k3d.yaml` were
added after this cluster existed — they are the intended fix for "pull QPS exceeded"
on a fresh create, not the path this session used (this session `crictl pull`-ed the
remainder).
**Status:** active

M1's shop is the Helm chart `open-telemetry/opentelemetry-demo`, not a hand-rolled
manifest and not docker-compose. The version is an argument to `helm upgrade --install`
in `chaos/up.ps1`. Bumping it is a deliberate commit, not a silent `helm repo update`.

k3d cluster name is `sentinel`. Demo namespace is `otel-demo`, so later Sentinel RBAC
cannot accidentally share a namespace with the target.

---

## D-021 — Milestone work lands through a pull request
**Decided by:** the user, recorded by Claude Sonnet 5.5 (Cursor)
**Date:** 2026-10-21
**Verified by:** n/a — process. First use is M1.
**Status:** active

From M1 onward, **major work goes through GitHub PRs**, not a direct push to `main`. A
milestone may be one PR or several; each PR is still one logical change. Small
documentation-only updates (handover, a decision entry, a README status line) may still
land on `main`.

Each of those PRs gets an **explainer pass**: an explore agent that does not write the
feature, and whose only job is to walk why / design / architecture / code so a human
can review without reverse-engineering the diff. The walkthrough goes in the PR body.

M0's history is already on `main` (pushed at the user's request before this rule). It is
not rewritten.

---

## D-020 — Plan v2.1: measure attributable recovery, then defer the rest
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** n/a — a plan. Nothing here has been built. The decisions are recorded so
M1 is not free to re-litigate them in code.
**Status:** active — amends D-008 (v2 kept at `docs/PLAN-v2.md`)

v2's finish line (the service is healthy, and the agent can prove it) stands. The ruler
did not. This entry records the amendments in `docs/PLAN.md` v2.1:

1. **Widen the remedy set, do not score injector-removal.** Primary-score faults are
   flagd flags the OpenTelemetry demo already ships and known-bad deploys. Chaos Mesh
   stays for infrastructure faults and for a test that the agent cannot delete experiment
   CRs. Pod-kill is a control-arm class (it self-heals).
2. **Three arms.** Agent, no-op, non-LLM baseline. The published number is
   recovery(agent) − recovery(no-op), with lift vs baseline beside it.
3. **Leakage is a test.** `ground_truth` is a separate database role. Every tool output
   is scanned.
4. **RCAEval is RE2-OB + RE3-OB.** There is no OTel-demo subset. Confirm the manifest
   before writing a loader; budget a parquet replay adapter. RE1 is out of scope.
5. **Statistics before scores.** n ≥ 20 per actionable class before a rate is quoted;
   Wilson 95% intervals; dev/test split frozen at M3; flake-tolerant CI.
6. **Audit log and injection suite move to M6**, ahead of write access. M9 keeps OPA,
   redaction and the LiteLLM proxy.
7. **Temporal owns incident control flow.** LangGraph is the diagnosis graph inside a
   Temporal activity. Write tools are four declarative verbs (`SetFlag`,
   `RollbackDeployment`, `ScaleDeployment`, `ApplyConfig`), each idempotent.
8. **Deferred until after M10:** the state ledger, standing approvals, the referee, and
   extracting `src/harness/`.
9. **Hours start being recorded at M1.** M0's 8-hour estimate was not measured. Remaining
   effort in v2.1 is a new forecast (~164 hrs), not a tighter measurement of v2's 166.

The two questions the audit left for a human are answered here, because the remediation
plan specified the answers and asked that this work not stop: widen the four-verb set;
keep the referee and ledger out of the first release.

---

## D-019 — Vendor the two documents the rules depend on
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** n/a — copies. The files exist at the paths CLAUDE.md and CONSTRAINTS.md
now name.
**Status:** active

`CLAUDE.md` and `CONSTRAINTS.md` required `../agentic-program/docs/01-conventions.md` and
`02-definition-of-done.md`. Those files are not in this repository. A clean clone of
Sentinel could not load the rules the working agreement tells an agent to follow.

Copied, unchanged, to `docs/inherited/`. Deviations from them still go in `OPEN_QUESTIONS.md`.
If `agentic-program` changes them, bring the change here as a commit.

---

## D-018 — Renumber deferred revisit points after the v2 milestone shift
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** n/a — documentation. Does not change any code.
**Status:** active — supersedes the revisit-at-M8 wording in D-003 and D-004

v2 inserted a cloud milestone at M8 and shifted governance and routing to M9. Several
decisions written against the v1 numbering were left pointing at the old numbers:

| Decision | Was | Is |
|---|---|---|
| D-003 LiteLLM proxy | revisit at M8 | revisit at M9 |
| D-004 two-tier routing | "L1 and M8" | L1 and M9 |
| ROLLBACK audit-log template | M8 | M6 (moved ahead of write access in v2.1) |
| OPEN_QUESTIONS cost-reconciliation / proxy | M8 | M9 |

The original entries are left as written (CONSTRAINTS #14). This entry is the correction.

---

## D-017 — The image is built from the lockfile, runs as non-root, and binds to loopback
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** each claim checked against the running system, not the file. Ports:
`docker compose ps` shows `127.0.0.1:…`, `/health` returns 200 on loopback and the machine's
LAN address (192.168.86.132) now refuses both :8000 and :5432. User: uid 10001 in both
images. Runtime image: `pytest`, `mypy`, `ruff`, `testcontainers` all absent, no `tests/`
directory, `sentinel.api` imports. Lock: adding a dependency absent from `uv.lock` makes
the build fail with "The lockfile at `uv.lock` needs to be updated, but `--locked` was
provided". Whole gate under the non-root user: `make check-docker` passes (lint, strict
typecheck, preflight, 53 tests).
**Status:** active — corrects D-007-era claim, see below

**I got this wrong in August and the record should say so.** When I committed `uv.lock` on
2026-08-29 my commit message said it made Docker builds reproducible. It did not: the
Dockerfile never copied it, so the lock was inert and every build re-resolved from
`pyproject.toml`'s ranges. Installed versions happened to equal the locked ones when checked
today, but only because both were produced close together in time; the lock was not an input.
I asserted a property without checking it, which is CONSTRAINTS #1.

Changes:
- **Lockfile is an input.** `COPY uv.lock`, and `uv sync --locked`, so a stale lock fails the
  build instead of silently re-resolving.
- **Two images from one Dockerfile.** `dev` (what compose runs: dev dependencies and tests)
  and `runtime` (no dev dependencies, no tests). `runtime` is the last stage, so a plain
  `docker build .` yields the one that cannot be mistaken for a development image.
- **Non-root.** uid 10001. Nothing here needs root, and a process that can be talked into
  running code should not hold it.
- **Loopback only.** Postgres (default password `sentinel`), Jaeger and the API were published
  on every interface. The API is unauthenticated and spends the provider quota per request.
  Authentication is M9; until then it must not be reachable from the network.

**Not done:** the runtime image has been built and inspected but not run as a deployment;
there is no CI building it yet (M8). Pinning the base image by digest is also left for M8.

---

## D-016 — The test suite may only run against a database named for testing
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** the hazard was observed, not inferred: after several suite runs the dev
database held 25 fake-model alerts, visible in `make fallback-rate`. After the change, running
the suite with the dev database as the target is refused at fixture setup with a clear message
and the 25 rows were still there afterwards. Two breaks (guard accepts anything; guard fooled
by a name merely ending in "test", e.g. `latest`) each failed the safety tests.
**Status:** active

`make test-docker` pointed the suite at the compose database the running app uses, and the
`pool` fixture truncates `alerts cascade` before each test. Running the tests destroyed
development data and filled it with fixtures. Harmless at M0, because the data was
disposable; M1 adds ground-truth tables with a foreign key to alerts, and a cascade would
take them with it.

Now: `make test-docker` uses a separate `sentinel_test` database, created on demand. The
suite refuses to start unless the database is named `test` or ends `_test`, checked twice —
against the URL at session start and against `select current_database()` immediately before
the truncate, since the second is what the server actually says. It is a refusal, not a
convention, because a convention is precisely what the old target violated.

Cleanup done as part of this: the 25 polluting rows and one live verification row were
removed from the dev database with `truncate alerts cascade`.

---

## D-015 — Preflight has a strict mode, because SKIP is the wrong answer in CI
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** 3 of 4 tests failed first (the fourth passed immediately, which was itself a
finding: see below). Two breaks — strict ignoring SKIP, and a missing model no longer failing
— each failed exactly the test naming them. Real runs: with a key, plain and strict both pass;
keyless, plain preflight exits 0 (SKIP) and strict exits 1.
**Status:** active

Preflight reports "could not check" (no API key, Ollama down) as SKIP and exits 0. That is
right for a developer without a key and wrong for CI: a clean checkout with no credentials
would run the whole gate, print two SKIPs, and go green having verified nothing — the exact
scenario preflight was written for (D-005). `--strict` makes a check that could not run a
failure, so green means the models were actually asked about. `make check-docker-strict` is
what CI should run; plain `make preflight` and `make check-docker` are unchanged.

**Finding for the docs phase:** the fourth test pins that a keyless run SKIPs. That passed
before any change, and it contradicts BUILD_LOG 2026-10-15, which records a
`FAIL ... NOT listed` for the keyless clean-clone scenario. By the code, that output cannot
have come from a keyless run. It needs reproducing and the log correcting by a superseding
entry (CONSTRAINTS #14 forbids editing it).

---

## D-014 — The fallback is an explicit signal, not an inference from the model name
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** 5 tests failed first. Five breaks (naive name comparison; provider signal
removed; span attribute removed; warning log removed; flag not persisted) each failed the
tests naming them. **One break initially survived** — removing the provider signal left all
30 tests green — which showed that signal was untested, not unnecessary; a test for the case
only it can detect was added, and the break then failed it.
**Status:** active

"Check the `model` field, never just the status code" was the repo's standing advice for a dead
primary (CLAUDE.md rule 3, HANDOVER, README). It does not work: the Groq primary answers
`openai/gpt-oss-120b` to a request for `groq/openai/gpt-oss-120b`, so a healthy primary
differs from its own request by a prefix on every call, and "compare them" cannot tell health
from failure. The answering provider is read from `custom_llm_provider`, falling back to the
requested name only when it is absent (the two paths disagree; see D-013).

`fallback_used` is now on the span (`sentinel.fallback_used`), in the log (a `llm.fallback`
warning), in the response, and persisted, so the rate is a query: `make fallback-rate`.

**Honest limits.** One detection case rests on a *synthetic* response (a dated model name from
a cross-provider fallback) because no OpenAI key was available; `tests/recorded.py` labels it.
Replace it with a real capture when one exists. There is still no alert on the rate; that
belongs to M9. Until then the signal exists and is visible, but someone has to look.

---
## D-013 — Cost can be unknown, failures are ledger rows, empty answers are errors
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** 8 tests failed first for the stated reasons (one was literally `assert 0 is
None`: an unpriceable model recorded as free). Six independent break-verifications each
failed exactly the tests naming that behaviour. One live request on the real stack:
`openai/gpt-oss-120b`, 141 µ$, `cost_source=litellm`, `finish_reason=stop`, one row, repeat
delivery deduplicated.
**Status:** active

Three quiet failures corrupted the ledger that "cost per incident" and M9's budget ceiling
will be computed from:

1. `_extract_cost` returned 0 on any error, so *unknown* and *free* were one number. Now
   `None` plus a `cost_source` (`litellm`, `local`, `unknown`). A local model is free by fact
   and recorded as such; the run total reports `unknown_cost_calls` so a floor is never
   presented as the answer.
2. A failed model call left no row, though `queries.py` said it must. It now does.
3. An empty completion was stored as a hypothesis. Reasoning models spend completion tokens
   thinking (36 of 46 in a recorded call), so a small `max_tokens` can leave nothing to say.
   Empty with `finish_reason=length` is terminal (retrying the same budget cannot help);
   empty otherwise is retriable; truncated-but-non-empty is kept and flagged.

**Found by checking the API, not assuming (CONSTRAINTS #2):** the answering provider cannot
be read one way. Groq's response has `custom_llm_provider=None` and a prefix-stripped
`model`; the Ollama fallback keeps its prefix, sets the provider, and still reports the dead
primary in `litellm_model_name`. Both shapes are recorded in `tests/recorded.py` so the tests
run against what LiteLLM really returns rather than a remembered guess. This is the same
class of error as D-005, and it is why those fixtures exist.

**Recorded unfinished:** `fallback_used` is not yet an explicit signal; that is the next
change, and it builds on the provider resolution added here.

---

## D-012 — No database connection is held across a model call
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** reproduced first — with a pool of 10 and 25 concurrent alerts, peak
concurrency inside the model call was exactly 10, and one connection was busy during the
call. After the change both tests pass; putting the call back inside a held connection fails
exactly those two tests and nothing else.
**Status:** active

The handler borrowed a connection for the whole request, including the model call, so each
in-flight alert pinned one of ten connections for as long as the model took (39 s for the
local fallback). The pool, not the model, was the concurrency ceiling, and the M10 load test
runs 20 concurrent incidents.

The handler is now three short database phases (claim, record, read back) around one model
call that holds none. No schema change; reversal is `git revert`.

**Still true, and not fixed here:** the route answers synchronously with the hypothesis. That
contract cannot survive M6, where an incident is a durable workflow that may wait hours for
approval. It will change to "accepted" then. The `api.py` docstring now says so rather than
claiming the move to LangGraph is "a move rather than a rewrite".

---

## D-011 — Alert identity comes from the alert, with an explicit `run_id` still winning
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** failing tests first (two of six failed for the stated reason), then four
separate break-verifications, each failing exactly the one test that names the broken
property: no derivation, no UTC normalisation, `starts_at` omitted from the key, `source`
omitted from the key.
**Status:** active

The idempotency invariant held only for senders that invent a UUID. Real ones do not:
Alertmanager sends a `fingerprint` and `startsAt` and repeats the notification, so every
redelivery got a fresh `uuid4` and opened a duplicate incident. The old test supplied the
one thing a real sender never does.

Identity is `(source, fingerprint, starts_at)`: the same firing redelivered collapses, the
same alert firing again later is a new incident, and an explicit `run_id` still wins. With
none of those, the alert gets a random id and is not deduplicated.

Rejected: hashing the summary as a last resort. It would silently merge next week's outage
into this week's, which is worse than a duplicate.

Not done: accepting Alertmanager's full grouped webhook body (a list of alerts under one
`groupKey`). That is an adapter, and the real shape should be confirmed against a live
Alertmanager before any code depends on it (CONSTRAINTS #2). It belongs with M1, when a real
alert source exists. Also open: one id still serves as both "alert" and "incident", though
several alerts usually fire for one incident. Revisit at M3.

---

## D-010 — An alert's arrival and its investigation are separate states
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** reproduced first — a failing test showed the retry returning `200`
`deduplicated` with no investigation and the log reading `alert.stored` then
`alert.deduplicated`. Then fixed, then break-verified twice: skipping the claim fails only
`test_retry_after_model_failure_reaches_the_model`; letting the claim ignore status fails
`test_concurrent_duplicate_delivery_calls_the_model_once` (message: "the model was called 2
times") and the original idempotency test.
**Status:** active

The M0 handler told callers to retry a failed model call (`503` + `Retry-After`) and then
turned the retry away: the alert row already existed, so `ON CONFLICT DO NOTHING` was read as
"already handled". The invariant test for that path asserted only that the alert survived. It
did not assert that a retry could succeed, so the contract was broken while green.

Fix: a status column (`received` → `investigating` → `investigated`) and a lease. The request
that inserts the row owns the claim. A conflicting delivery must win `CLAIM_ALERT` before it
may call the model; one `UPDATE` is the mutual exclusion. On any failure the claim is
released so the retry works; a dead worker's claim expires after `claim_lease_s` (180 s, above
the slowest legitimate primary-timeout-then-fallback).

Rejected: deleting the alert row on failure. That violates invariant 1 (an alert is never
lost to a provider outage), the property the row exists to guarantee.

**Spec impact, for the human:** `SPEC.md` says it is never edited by a coding agent, so it is
untouched. It needs one added line under "Failure scenarios": *model failure then retry →
the retry is investigated, not deduplicated.*

---

## D-009 — Remove the vendored kfc spec-workflow rather than adopt it
**Decided by:** Claude Opus 5 (Claude Code), at the user's direction
**Date:** 2026-10-15
**Verified by:** n/a — tooling removal. `make check-docker` unaffected; nothing in the
repo referenced it.
**Status:** active — reverts `e221af4`

`.claude/agents/kfc/*` was vendored on 2026-08-30 and never used. Every file still carried
its 2026-07-31 download timestamp, `.claude/specs/` was never created, and no README, plan,
decision, handover or Makefile target referenced it. It is upstream Kiro-For-Claude-Code
boilerplate, unadapted.

Running it as-is would have conflicted with this repo's own rules in ways that are concrete,
not stylistic:

| kfc requires | This repo requires |
|---|---|
| `{module}.test.ts`, Jest, TypeScript interfaces | Python 3.12 and `pytest` |
| A "Mock Strategy" per test doc | `CONSTRAINTS.md` #3 — never mock the datastore |
| Done = flipping `- [ ]` to `- [x]`, running nothing | `CONSTRAINTS.md` #1 — never claim it works without running it |
| Bans deploy, perf-measurement and end-to-end tasks | DoD Gates 1 and 3 require them; v2's premise is an executed, verified fix |
| Writes only to `.claude/specs/` | The attribution rule — decisions recorded here |
| "Do not tell the user which step we are on" | Always report a failing gate plainly |
| `spec-judge` deletes every candidate it reviewed | Supersede an entry; do not rewrite it |

It also scored candidate documents 25% on **Innovation**, the wrong target for a repo built
around verification, and would have stood up a second planning hierarchy competing with
`SPEC.md` + `docs/PLAN.md` — the failure `D-007` already ruled against.

Adapting it would mean rewriting `spec-test.md`, `spec-impl.md` and the task-exclusion list
in `spec-tasks.md` before first use. The repo already has a working spine: `SPEC.md` →
invariants → break-verified tests → five gates. `e221af4` was deliberately structured as a
single revertible commit for exactly this outcome.

---

## D-008 — Sentinel v2: verified recovery, governed state, cloud as a milestone
**Decided by:** the user, with Claude Opus 5.5 (Claude Code) drafting
**Date:** 2026-10-12
**Verified by:** NOT VERIFIED — plan change only; no code changed
**Status:** active — supersedes the v1 plan (kept at `docs/PLAN-v1.md`)

v1 aimed at diagnosis accuracy on RCAEval and stopped at a proposed fix. That made the
core a classifier in a crowded category (HolmesGPT, opensre, ongrid, Datadog Bits AI).
v2 moves the finish line to verified recovery: the agent executes an approved fix and an
independent SLO probe confirms it, with automatic rollback otherwise. It adds a governed
state ledger (after arXiv 2606.30306), enforcement through Kubernetes RBAC and a held-out
referee rather than prompts, and a cloud/GitOps milestone (Terraform, EKS, Helm, ArgoCD,
GitHub Actions), because the user wants the project to run end to end, from model to
cloud. Reusable code is marked off in `src/harness/` for a possible second project
(Apprentice); it is not extracted until one exists.

M0 is unaffected. RCAEval stays as the secondary diagnosis score. Milestones go from ten
to eleven, about 142 to 166 hours.

---

## D-007 — Adopt four collaboration documents, defer the rest
**Decided by:** Claude Opus 5 (Claude Code), at the user's direction
**Date:** 2026-08-30
**Verified by:** n/a — process decision
**Status:** active

The AI Collaboration Field Guide proposes nine documents. Adopting all nine would repeat
the failure that made `agentic-program/` unreadable: documentation volume outrunning the
work it describes.

Adopted now: `HANDOVER.md`, `DECISIONS.md`, `CONSTRAINTS.md`, `ROLLBACK.md`. Each closes a
gap that has already caused a real failure in this repo.

Deferred with explicit triggers in `OPEN_QUESTIONS.md`: `FLOW.md` (at M3),
`BUG.md`/`FEATURE.md` (when `BUILD_LOG.md` stops scaling), OpenLLMetry (evaluate at M3).

Rejected: a separate `ARCHITECTURE.md`. `README.md` and `docs/PLAN.md` already cover it;
a third copy would drift out of sync with both.

---

## D-006 — Primary model is `groq/openai/gpt-oss-120b`
**Decided by:** Claude Opus 5 (Claude Code)
**Date:** 2026-08-30
**Verified by:** live request — `investigations[0].model` = `openai/gpt-oss-120b`,
cost 178 µ$, matching Jaeger span and Postgres row
**Status:** active — supersedes D-005

`llama-3.3-70b-versatile` does not exist on Groq. `GET /v1/models` with a real key returns
no Llama models at all; Groq's own docs page still lists it. Docs lag the API.

Apache-2.0 open weights, despite `openai/` in the identifier. `qwen/qwen3.8-27b` is the
alternative if that naming ever causes confusion.

**The lesson, generalised:** an authoritative answer comes from the API you are about to
call, not from prose about it. Now enforced by `make preflight`.

---

## D-005 — Primary model set to `groq/llama-3.3-70b-versatile`
**Decided by:** Cursor agent (model/version not recorded — itself the problem)
**Date:** 2026-08-30
**Verified by:** **NOT VERIFIED.** Config changed and committed; never executed.
**Status:** superseded by D-006

The model did not exist. The change looked correct in review, was committed, and broke
silently — the fallback absorbed the failure and every request still returned `200 OK`.

Two failures compounded: an unverified change, and no record of which agent made it. This
entry is why the attribution rule at the top of this file exists.

---

## D-004 — Both models are open weights; the split is hosted vs local
**Decided by:** Claude Opus 5, corrected after the user challenged it
**Date:** 2026-08-30
**Verified by:** n/a — design decision, reflected in `config.py` and `docs/PLAN.md`
**Status:** active

The M0 scaffold shipped `primary_model = "anthropic/claude-sonnet-5"` — a careless default,
not a decision, and contrary to the project's premise. It also meant the primary path never
executed once, since no key was present.

Open-weights, local-vs-hosted, and free-vs-priced are three independent properties. An open
model on a priced endpoint is what exercises the cost path; a closed model was never
required. The two-tier split in L1 and M8 means small-local vs large-hosted.

---

## D-003 — LiteLLM SDK, not the LiteLLM proxy
**Decided by:** Claude Opus 5
**Date:** 2026-08-29
**Verified by:** live fallback fired and was visible as `gen_ai.response.model`
**Status:** active — revisit at M8

The proxy is another service to run for identical M0 behaviour. Lost: central per-key spend
caps and a shared cache. Both are the point of M8, so it moves then.

---

## D-002 — Jaeger at M0, not Langfuse
**Decided by:** Claude Opus 5
**Date:** 2026-08-29
**Verified by:** trace inspected end to end; span attributes confirmed via Jaeger API
**Status:** active — revisit at M3

Self-hosting Langfuse v3 needs ClickHouse, Redis and MinIO alongside Postgres — four extra
services before any agent code exists. Jaeger is one container and speaks OTLP natively.
Lost: prompt-level inspection and cost dashboards. Cost is captured in Postgres regardless,
so the M0 gate is unaffected. Instrumentation is standard OTel, so this is an exporter
change, not a rewrite.

---

## D-001 — Sentinel is one repo with ten milestones, not fifteen projects
**Decided by:** Claude Opus 5, at the user's direction
**Date:** 2026-08-29
**Verified by:** n/a — programme decision
**Status:** active

`agentic-program/` taught the same seven layers through fifteen disconnected projects.
Nothing composed, so nothing stuck, and the user could not read it. One system where each
milestone visibly depends on the last replaces it. Its conventions and five DoD gates are
kept and applied per milestone.
