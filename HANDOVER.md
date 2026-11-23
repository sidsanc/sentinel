# Handover

Where things stand **right now**. Not history — that's `BUILD_LOG.md`.
Rewritten at the end of every session. If it disagrees with reality, reality wins and this
file is stale: fix it before doing anything else.

---

**Last updated:** 2026-11-22 · by Claude Opus 5 (Claude Code), D-023–D-025 pushed, D-026 decided

## Where we are

**M0 is done.** `main` now carries the D-023/D-024/D-025 design amendments (doc-only,
landed directly per rule 8). **M1 cluster bootstrap is verified on this machine** and its
three commits are pushed to the open PR: https://github.com/sidsanc/sentinel/pull/1
(branch `m1-cluster`, explainer in the body). Do not start M2. Do not merge until
reviewed. The flagd flag-name record lives on that branch and reaches `main` when it
merges — do not re-derive it here.

The primary score is recovery attributable to the agent on faults with a legitimate
operator remedy (flagd + known-bad deploys), minus a no-op arm, beside a non-LLM baseline.

**Read D-023 before writing any M1 code.** An independent three-vendor design review
(2026-11-20) changed the ruler before it was built: the baseline is now blind, the write
set is three verbs not four, enforcement needs a ValidatingAdmissionPolicy because RBAC
has no field granularity, the oracle moves out of the cluster, and the recovery deadline
is measured rather than chosen. `docs/PLAN.md` is amended; the unresolved items are the
last section of `OPEN_QUESTIONS.md`.

D-024 then added what D-023 had left out, at the user's instruction: `docs/PLAN.md` §11 now
carries the users and jobs, seven numbered non-goals, six trust boundaries, what Sentinel
does when Sentinel is broken, and versioning. The last of those found a real M6 constraint
nobody had written down: **an incident workflow paused at approval for hours cannot have a
new worker deployed underneath it** without non-deterministic replay. M6 owes a named test
for that.

**D-025 answered the prior-art question, and the answer stings.** `SRE-Marathon`
(arXiv 2609.33023, Sep 2026) already does no-action-arm attribution with a non-LLM Runbook
baseline on this same Astronomy Shop. PLAN §1's novelty claim was false and is rewritten.
Its published result matters more than the collision: **a rule-based Runbook scores 33.5
where the best pure LLM agent scores 25.9.** Expect `lift_vs_script` at or below zero and
design for it.

What survives: nothing gates a *rollback* on an independent probe (2 of 23 OSS projects
verify at all, none acts on it); enforcement that survives a stolen token; no benchmark
measures a human-gated operator; and a difference of binary recovery rates with Wilson
intervals, where the published numbers carry none.

**D-026 settled the Argo Rollouts question: write our own probe.** A standalone
`AnalysisRun` really is reconciled with no owner check, and a `job` provider turns an exit
code into a verdict — both undocumented, both read from source, **neither run here.** But
the controller and its providers live *inside* the cluster, which is the failure domain
D-023 moved the oracle out of, and the automatic revert belongs to the `Rollout` controller,
not to the run. Taken instead, and new to the plan: **three-valued verdicts** with
`Inconclusive` pausing for a human, and **a verdict as N measurements** with a tolerated-
failure count rather than one sample. Do not install Argo Rollouts.

**Next action:** M1's injector, the outside SLO probe in that three-valued vocabulary, and
the blind baseline arm, per D-023. Read SRE-Marathon first (D-025) — its fault taxonomy
and Runbook are reusable as the blind baseline, and reading prior art is now an M1
prerequisite, not an M5 chore.

## What runs

```bash
make up                  # Postgres + Jaeger + API, then migrations
make check-docker        # lint + mypy --strict + preflight + 53 tests   <- use this
make cluster-up          # k3d sentinel + otel-demo chart 0.42.6
make shop-forward        # store :8080, flags :8080/feature/
make cluster-down        # delete the k3d cluster
make fallback-rate       # share of answers in the last 24h served by the FALLBACK model
make smoke               # one alert end to end
```

k3d cluster `sentinel` and helm release `otel-demo` (namespace `otel-demo`, context
`k3d-sentinel`, API `https://127.0.0.1:6550`) were **deployed** this session. Flag
names are in `OPEN_QUESTIONS.md`. A `make shop-forward` may still be running.

## What to watch out for

- **Never helm-install onto `docker-desktop`.** `chaos/up.ps1` refuses any context
  other than `k3d-sentinel`. The first create's native-exit miss did exactly that.
- **Starting Docker Desktop repoints kubectl to `docker-desktop`.** It happens on every
  Docker start, silently. Cluster Makefile targets now pass `--context $(KUBE_CONTEXT)`;
  any new kubectl call must too. Check with `kubectl config current-context` before
  trusting a bare `kubectl`.
- **`host.docker.internal` is not the k3d API on this host.** Use `127.0.0.1:6550`.
- **`make fallback-rate` is the dead-primary check.** Comparing `model` to the request
  name is not a check.
- **The test suite refuses to run against the dev database.** It uses `sentinel_test`.
- **Use `make check-docker`, not `make check`.**
- **Docker Desktop is usually not running.** Start it and allow ~20–80 s before `make up`.
- **PowerShell mangles JSON passed to `curl.exe -d`.** Send the body from a file.
- `.env` is gitignored and holds `GROQ_API_KEY`. Name yourself in `DECISIONS.md`.
- **Do not create `src/harness/`** without an import-linter contract in the same commit.

## In progress

**M1, first PR open.** Cluster bootstrap only. Later M1 PRs: Chaos Mesh (infra only), SLO
oracle, no-op/baseline arms, `ground_truth` role + down-migration, leakage scanner,
RCAEval manifest then adapter. Hours in `docs/HOURS.md`.
**From M1, major work goes through PRs** (D-021). Each PR gets an explainer pass in
the body.

## Needs a human

- **`SPEC.md` still needs one line**, and it is "never edited by a coding agent": under
  *Failure scenarios*, add *model failure then retry → the retry is investigated, not
  deduplicated*. M0 is closed with this named gap.
- **Review and merge [PR #1](https://github.com/sidsanc/sentinel/pull/1)** (cluster bootstrap).

## Next

Finish M1's gate before starting M2. Chaos Mesh next, still not as scored recoveries.
Confirm the RCAEval RE2-OB / RE3-OB manifest before writing a loader.

## Read these first, in this order

| File | For |
|---|---|
| `CLAUDE.md` | The working agreement; loads automatically |
| `docs/PLAN.md` | v2.1 — M1 is the ruler |
| `BUILD_LOG.md` (latest entries) | What broke, including k3d on this host |
| `docs/EXPLAIN-M0.md` | How the current system works |
| `CONSTRAINTS.md` | What you must not do |
| `DECISIONS.md` | D-010 to D-022 |
| `ROLLBACK.md` | How to undo what you are about to do |
