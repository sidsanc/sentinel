# Handover

Where things stand **right now**. Not history — that's `BUILD_LOG.md`.
Rewritten at the end of every session. If it disagrees with reality, reality wins and this
file is stale: fix it before doing anything else.

---

**Last updated:** 2026-10-21 · by Claude Sonnet 5.5 (Cursor), executing the audit remediation

## Where we are

**M0 is closable.** Phase 0 (code), Phase 1 (docs) and Phase 2 (plan v2.1) of the audit
remediation are done. The plan of record is `docs/PLAN.md` (v2.1, D-020). v2 is kept at
`docs/PLAN-v2.md`. Do not start M1 until a human adds the one `SPEC.md` line (below).

The primary score is no longer "verified recovery on Chaos Mesh faults". It is
**recovery attributable to the agent** on faults that have a legitimate operator remedy
(flagd + known-bad deploys), minus a no-op arm, beside a non-LLM baseline.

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
  name is not a check. If the rate is not near zero, the primary is down or flapping.
- **The test suite refuses to run against the dev database.** It uses `sentinel_test`.
- **After changing dependencies, run `uv lock` and commit `uv.lock`.** The image build
  uses `--locked`.
- **Down-migrations are lossy and say so.** Read `ROLLBACK.md` before using one.
- **Ports are loopback-only** (127.0.0.1). Do not widen until M9 adds authentication.
- **Use `make check-docker`, not `make check`.** Windows Application Control blocks
  `tiktoken` and the `mypy` binary on the host.
- **Docker Desktop is usually not running.** Start it and allow ~20–80 s before `make up`.
- **PowerShell mangles JSON passed to `curl.exe -d`.** Send the body from a file.
- `.env` is gitignored and holds `GROQ_API_KEY`. Name yourself in `DECISIONS.md`.

## In progress

Nothing in the remediation plan is left. Next milestone is M1.

## Needs a human

- **`SPEC.md` needs one line**, and it is "never edited by a coding agent": under
  *Failure scenarios*, add *model failure then retry → the retry is investigated, not
  deduplicated*.
- **Local commits are unpushed.** Origin is still at the August history. Push is your
  call; this session did not push.
- Confirm you accept D-020 (widen remedies; defer referee and ledger). The remediation
  plan specified those answers; they are now in `docs/PLAN.md`.

## Next

1. Human adds the `SPEC.md` line.
2. **M1 — the ruler**, as specified in plan v2.1. First session starts `docs/HOURS.md`.
   Confirm flagd flag names against the running demo. Confirm the RCAEval RE2-OB /
   RE3-OB manifest before writing a loader. Do not inject Chaos Mesh faults as the
   scored recovery set.
3. Do not create `src/harness/` without an import-linter contract in the same commit.

## Read these first, in this order

| File | For |
|---|---|
| `CLAUDE.md` | The working agreement; loads automatically |
| `BUILD_LOG.md` (latest two 2026-10-21 entries) | What the audit found, and that the docs/plan caught up |
| `docs/PLAN.md` | v2.1 — the eleven milestones as they stand now |
| `docs/EXPLAIN-M0.md` | How the current system works |
| `CONSTRAINTS.md` | What you must not do |
| `DECISIONS.md` | D-010 to D-020 are the audit decisions |
| `ROLLBACK.md` | How to undo what you are about to do |
| `docs/inherited/` | Conventions and the five DoD gates |
