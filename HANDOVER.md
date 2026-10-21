# Handover

Where things stand **right now**. Not history — that's `BUILD_LOG.md`.
Rewritten at the end of every session. If it disagrees with reality, reality wins and this
file is stale: fix it before doing anything else.

---

**Last updated:** 2026-10-21 · by Claude Sonnet 5.5 (Cursor), closing M0 and starting M1

## Where we are

**M0 is done.** Cost path closed, audit defects fixed, docs match the system, plan is
v2.1. `main` is pushed to origin (`e5ce945`). Next milestone is **M1 — the ruler**.

The primary score is recovery attributable to the agent on faults with a legitimate
operator remedy (flagd + known-bad deploys), minus a no-op arm, beside a non-LLM baseline.

## What runs

```bash
make up                  # Postgres + Jaeger + API, then migrations
make check-docker        # lint + mypy --strict + preflight + 53 tests   <- use this
make check-docker-strict # same, but preflight fails if it could not run (use in CI)
make test-docker         # the suite, in a separate sentinel_test database
make preflight           # do the configured models actually exist?
make fallback-rate       # share of answers in the last 24h served by the FALLBACK model
make smoke               # one alert end to end
```

## What to watch out for

- **`make fallback-rate` is the dead-primary check.** Comparing `model` to the request
  name is not a check.
- **The test suite refuses to run against the dev database.** It uses `sentinel_test`.
- **After changing dependencies, run `uv lock` and commit `uv.lock`.**
- **Down-migrations are lossy and say so.** Read `ROLLBACK.md` before using one.
- **Ports are loopback-only** (127.0.0.1). Do not widen until M9 adds authentication.
- **Use `make check-docker`, not `make check`.**
- **Docker Desktop is usually not running.** Start it and allow ~20–80 s before `make up`.
- **PowerShell mangles JSON passed to `curl.exe -d`.** Send the body from a file.
- `.env` is gitignored and holds `GROQ_API_KEY`. Name yourself in `DECISIONS.md`.
- **Do not create `src/harness/`** without an import-linter contract in the same commit.

## In progress

**M1.** Cluster bootstrap (k3d + OpenTelemetry demo), flagd faults confirmed against the
live config, Chaos Mesh for infra classes, SLO oracle, no-op/baseline arms, `ground_truth`
role, leakage scanner, RCAEval manifest then adapter skeleton. Hours in `docs/HOURS.md`.
**From M1, major work goes through PRs** (D-021), not a direct push to `main`.
Each of those PRs gets an explainer pass (why / design / architecture / code) in the
PR body before you are asked to merge.

## Needs a human

- **`SPEC.md` still needs one line**, and it is "never edited by a coding agent": under
  *Failure scenarios*, add *model failure then retry → the retry is investigated, not
  deduplicated*. M0 is closed with this named gap.

## Next

Finish M1's gate before starting M2. Confirm flagd flag names against the running demo.
Confirm the RCAEval RE2-OB / RE3-OB manifest before writing a loader. Do not inject Chaos
Mesh faults as the scored recovery set.

## Read these first, in this order

| File | For |
|---|---|
| `CLAUDE.md` | The working agreement; loads automatically |
| `docs/PLAN.md` | v2.1 — M1 is the ruler |
| `BUILD_LOG.md` (latest entries) | What broke, including the audit |
| `docs/EXPLAIN-M0.md` | How the current system works |
| `CONSTRAINTS.md` | What you must not do |
| `DECISIONS.md` | D-010 to D-020 |
| `ROLLBACK.md` | How to undo what you are about to do |
