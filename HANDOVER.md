# Handover

Where things stand **right now**. Not history — that's `BUILD_LOG.md`.
Rewritten at the end of every session. If it disagrees with reality, reality wins and this
file is stale: fix it before doing anything else.

---

**Last updated:** 2026-10-12 · by Claude Opus 5.5 (Claude Code)

## Where we are

**The plan is now v2** (`docs/PLAN.md`, D-008): eleven milestones, verified recovery as the
primary score, a governed state ledger, and a cloud milestone (M8). v1 is in
`docs/PLAN-v1.md`. Only docs changed; no code.

**M0 is complete.** All five DoD gates pass. The gate — "point at the trace and state the
cost of that request in dollars" — is met at **$0.000178**, cross-checked in the API
response, the `investigations` row, and the Jaeger span.

**M1 has not started.** Under v2 it also builds the SLO recovery oracle.

## What runs

```bash
make up            # Postgres + Jaeger + API, then migrations
make check-docker  # lint + mypy --strict + 7 tests   <- use this, not `make check`
make smoke         # one alert end to end
make trace         # Jaeger UI at :16686
```

## What to watch out for

- **Use `make check-docker`, not `make check`.** Windows Application Control blocks
  `tiktoken` (imported by LiteLLM) and the `mypy` binary on the host. The container is
  unaffected. `make check` is for Linux/CI.
- **Docker Desktop is often not running.** Start it and wait ~80s before `make up`.
- **A dead primary model is invisible.** The fallback absorbs it and you still get
  `200 OK`. Always check the `model` field in the response, never just the status code.
  Run `make preflight` to catch this before it bites.
- `.env` is gitignored and holds `GROQ_API_KEY`. `.env.example` lists every variable.
- Two agents work in this repo (Claude Code, Cursor). Record which one made a change in
  `DECISIONS.md` — an unattributed change already shipped a broken model once.

## In progress

Uncommitted changes from 2026-09-01 are still in the tree (Makefile, `llm.py`, `api.py`,
`migrate.py`, tests, `OPEN_QUESTIONS.md`, plus untracked `CONSTRAINTS.md`, `DECISIONS.md`,
`HANDOVER.md`, `ROLLBACK.md`, `src/sentinel/preflight.py` and `migrations/001_init.down.sql`). They predate v2. Review and commit them on their own before any v2 work.
The v2 doc changes (2026-10-12) are also uncommitted.

## Next

1. Commit the 2026-09-01 changes, then the v2 plan, as separate commits.
2. **M1** — decide the RCAEval subset and the SLO thresholds for the recovery oracle
   (`OPEN_QUESTIONS.md`). Leaning: the OTel-Demo-derived subset, for continuity with the
   live cluster.
2. Before writing any M2 tool, `curl` the API it wraps and confirm the response shape.
   See the Groq lesson in `BUILD_LOG.md`.

## Read these first, in this order

| File | For |
|---|---|
| `docs/EXPLAIN-M0.md` | How the current system works, from first principles |
| `docs/PLAN.md` | The ten milestones and the seven layers |
| `CONSTRAINTS.md` | What you must not do |
| `DECISIONS.md` | Why things are the way they are, and who decided |
| `ROLLBACK.md` | How to undo what you are about to do |
| `BUILD_LOG.md` | What broke before, so you don't rediscover it |
