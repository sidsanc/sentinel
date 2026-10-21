# Handover

Where things stand **right now**. Not history — that's `BUILD_LOG.md`.
Rewritten at the end of every session. If it disagrees with reality, reality wins and this
file is stale: fix it before doing anything else.

---

**Last updated:** 2026-10-21 · by Claude Sonnet 5.5 (Cursor), executing the audit remediation

## Where we are

**M0 is reopened.** An audit found defects its tests could not see — a retry that silently did
nothing, idempotency that only worked for senders inventing a UUID, a pool that capped
concurrency, unknown cost recorded as free, a fallback signal that never worked, and a test
target that wiped dev data and did not run on this host at all. Eleven commits fixed them, each
reproduced first and break-verified. The full account is the 2026-10-21 entry in `BUILD_LOG.md`.

The code is in better shape than the docs. **M0 closes again when DoD gates 4 and 5 pass**, which
needs the docs phase below. Do not start M1 before then (CONSTRAINTS: one milestone at a time).

**The plan is v2** (`docs/PLAN.md`, D-008). The audit also found problems *in the plan itself*;
they are written down but **not yet acted on**, see "Next".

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

- **`make fallback-rate` is the dead-primary check.** The old advice — "check the `model`
  field" — does not work (the primary differs from its own request by a prefix on every call).
  If the rate is not near zero, the primary is down or flapping. Nothing alerts on it yet.
- **The test suite refuses to run against the dev database.** It uses `sentinel_test`, created
  on demand, and aborts if the name is not `test` or `*_test`. Do not weaken that to make a run
  pass.
- **After changing dependencies, run `uv lock` and commit `uv.lock`.** The image build uses
  `--locked`; a stale lock now fails the build, deliberately.
- **Down-migrations are lossy and say so.** 003's reversal deletes failed-attempt rows and
  rewrites unknown costs to 0. Read `ROLLBACK.md` before using one.
- **Ports are loopback-only** (127.0.0.1). The API is unauthenticated and spends the provider
  quota per request. Do not widen the binding until M9 adds authentication.
- **Tests use recorded LiteLLM shapes** (`tests/recorded.py`). One is synthetic and labelled so.
  If LiteLLM's responses change, regenerate from a real call; do not edit by hand.
- **Use `make check-docker`, not `make check`.** Windows Application Control blocks
  `tiktoken` and the `mypy` binary on the host.
- **Docker Desktop is usually not running.** Start it and allow ~20–80 s before `make up`.
- **PowerShell mangles JSON passed to `curl.exe -d`** (strips the quotes → a 422). Send the body
  from a file: `--data-binary "@body.json"`.
- `.env` is gitignored and holds `GROQ_API_KEY`. More than one agent works in this repo;
  record which, in `DECISIONS.md`.

## In progress

Remediation of the audit, in the order of the plan:

- **Phase 0 (code): done.** B1–B7 above. Details in `BUILD_LOG.md`.
- **Phase 1 (docs): pending.** Stale milestone numbers in `ROLLBACK.md` / `DECISIONS.md` /
  `OPEN_QUESTIONS.md`; `docs/building-sentinel.html` is still v1; `EXPLAIN-M0.md` references a
  `make dev` that does not exist; README and CLAUDE.md still say "check the model field";
  rules point at `../agentic-program/docs/` which is outside the repo; `.claude/` is untracked
  although this file used to claim a clean tree.
- **Phase 2 (plan v2.1): pending.** The plan has problems of its own (below).

## Needs a human

- **`SPEC.md` needs one line**, and it is "never edited by a coding agent": under *Failure
  scenarios*, add *model failure then retry → the retry is investigated, not deduplicated*.
- **22 commits are unpushed.** Origin is still at the August history.
- Two decisions the plan left open, needed before Phase 2: whether the redesigned primary score
  keeps the closed four-verb remedy set or widens it, and whether the referee and state ledger
  stay in scope for the first release.

## Next

1. **Phase 1, the docs**, then re-state DoD gates 4 and 5 and close M0 for real.
2. **Phase 2, plan v2.1** — before M1 builds anything, because M1 builds the ruler and the ruler
   is what the audit found unsound:
   - Chaos Mesh faults are mostly **not fixable by the four planned verbs** (its docs say recovery
     is deleting the experiment), and pod-kill self-heals — so "verified recovery" needs a
     **no-op control arm** and a **non-LLM baseline**, and fault classes whose fix is a legitimate
     operator action (the OTel demo ships flagd fault flags for exactly this).
   - **RCAEval has no OTel-demo-derived subset.** Its systems are Online Boutique, Sock Shop and
     Train Ticket. The "leaning: OTel-Demo-derived" in `OPEN_QUESTIONS.md` is wrong.
   - The agent's Kubernetes tools can read **ground truth** (Chaos Mesh CRs and events): needs a
     leakage test.
   - No statistical design (5/5 only bounds the rate at ~55%).
   - M6 gives the agent write access before M9's audit log and injection screening.
3. Then **M1**. Start recording actual hours.

## Read these first, in this order

| File | For |
|---|---|
| `CLAUDE.md` | The working agreement; loads automatically |
| `BUILD_LOG.md` (latest entry) | What the audit found and what is still open |
| `docs/EXPLAIN-M0.md` | How the current system works (partly stale: docs phase) |
| `docs/PLAN.md` | The eleven milestones and the seven layers (v2) |
| `CONSTRAINTS.md` | What you must not do |
| `DECISIONS.md` | Why things are the way they are, and who decided (D-010 to D-017 are new) |
| `ROLLBACK.md` | How to undo what you are about to do |
