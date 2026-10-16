# Sentinel — working agreement

An always-on operator for a Kubernetes service: it diagnoses faults, fixes them with human
approval, and proves the fix worked. Eleven milestones; **M0 is done**, M1 is next.

This file exists so the steering documents actually load. Everything below is a pointer or
a rule you will otherwise learn the hard way.

## Read before changing anything

| File | For |
|---|---|
| `HANDOVER.md` | Where things stand **right now**. Start here. |
| `CONSTRAINTS.md` | What you must never do. 14 nevers, 5 always. |
| `DECISIONS.md` | Why things are this way, and **who decided** |
| `ROLLBACK.md` | How to undo what you are about to do |
| `docs/PLAN.md` | The eleven milestones and the seven layers (v2) |
| `docs/EXPLAIN-M0.md` | How the current system works, from first principles |
| `BUILD_LOG.md` | What broke before, so you don't rediscover it |
| `SPEC.md` | M0's invariants — each maps to a `test_invariant_*` test |

Inherited conventions live in `../agentic-program/docs/01-conventions.md` (Python 3.12,
`uv`, `ruff`, `mypy --strict`, `asyncpg` with hand-written SQL, no ORM) and the five
definition-of-done gates in `02-definition-of-done.md`.

## Commands

```bash
make up            # Postgres + Jaeger + API, then migrations
make check-docker  # lint + mypy --strict + preflight + tests   <- use this
make preflight     # do the configured models actually exist?
make smoke         # one alert end to end
make trace         # Jaeger UI at :16686
```

**Use `make check-docker`, not `make check`.** Windows Application Control blocks
`tiktoken` (imported by LiteLLM) and the `mypy` binary on the host. The container is
unaffected; `make check` is for Linux and CI.

## Rules worth repeating here

1. **Never claim something works without running it.** A config change is not a verified
   change. An unverified model change shipped broken once (`D-005`).
2. **Trust the API, never the docs about it.** `curl` the endpoint and confirm the response
   shape before writing code against it. A provider's docs page listed a model its API had
   already retired (`D-006`). `make preflight` now enforces this for models.
3. **A dead primary model is invisible.** The fallback absorbs it and the request still
   returns `200 OK`. Check the `model` field in the response, never just the status code.
4. **Never mock the datastore.** Real Postgres via testcontainers. Mock the *model*, always.
5. **Break-verify every invariant test** — remove the invariant, watch that named test fail,
   restore. Three tests once passed with their invariant deliberately removed.
6. **Name yourself in `DECISIONS.md`**, and say whether the change was verified or only
   written. More than one agent works in this repo.
7. **Schema change ships its reversal in the same commit** — a `.down.sql` plus a
   `ROLLBACK.md` entry.
8. **One logical change per commit.** Don't start a milestone before the current one's gate
   is met.
9. **Update `HANDOVER.md` at the end of the session.** Five lines is enough.
10. **Report a failing gate plainly.** 80% done with the gaps named beats "complete" that
    isn't.

## Shape of the thing

`src/harness/` is reusable platform code and **must never import from `src/sentinel/`**.
`src/sentinel/` is the domain. The seam is marked now and extracted only when a second
project uses it. Neither `src/harness/` nor the v2 directories (`mcp/`, `chaos/`,
`console/`, `deploy/`) exist yet — M1 draws the first of them.
