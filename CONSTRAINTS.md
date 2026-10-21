# Constraints

What an agent working in this repo **must not** do. Short by design — a long list is an
ignored list.

"Allow" means scoped permission, not blanket permission. If a change requires breaking one
of these, stop and ask; do not decide unilaterally.

---

## Never

1. **Never claim something works without running it.** A config change is not a verified
   change. This rule exists because an unverified model change shipped broken (`D-005`).
2. **Never trust documentation about an API over the API itself.** `curl` the endpoint,
   confirm the response shape, then write the code that depends on it.
3. **Never mock the datastore in a test.** Real Postgres via testcontainers, or the compose
   Postgres. Mocking hides exactly the bugs this project exists to catch. Mocking the
   *model* is required, not optional.
4. **Never mark a milestone done with a skipped, disabled, or `xfail` test.**
5. **Never add an invariant test without break-verifying it** — remove the invariant,
   watch the named test fail, restore. An untested invariant test proves nothing
   (`BUILD_LOG.md`, 2026-08-29: this caught three tests that proved nothing).
6. **Never call a model provider SDK outside `src/sentinel/llm.py`.** Every model call goes
   through `complete()` so bounds, fallback, cost capture and tracing apply in one place.
7. **Never hardcode a model name in library code.** It comes from config.
8. **Never issue a model call without both `max_tokens` and a timeout.** Unbounded
   generation and unbounded waiting are both bugs.
9. **Never store money or token counts as floats.** Integer microdollars. Summing floats
   loses cents across a benchmark run.
10. **Never write schema changes without a matching down-migration** and a `ROLLBACK.md`
    entry, in the same commit.
11. **Never commit `.env`, an API key, or any credential.** `.env.example` documents the
    variable; the value stays local.
12. **Never let an agent execute a remediation against a real system without human
    approval.** From M6 this is enforced in code. Until then it is enforced here.
13. **Never add a dependency without recording why in `DECISIONS.md`.** Every dependency is
    a permanent liability.
14. **Never retro-edit `BUILD_LOG.md` or `DECISIONS.md`** to make past reasoning look
    better. Supersede an entry; do not rewrite it.

## Always

- **Always name yourself.** Every `DECISIONS.md` entry records which agent or person
  decided, and whether it was verified or only written.
- **Always update `HANDOVER.md` at the end of a session.** Five lines is enough.
- **Always follow [`docs/inherited/01-conventions.md`](docs/inherited/01-conventions.md)**
  — Python 3.12, `uv`, `ruff`, `mypy --strict`, `asyncpg` with hand-written SQL in
  `queries.py`, no ORM, numbered `.sql` migrations, `pydantic-settings` from env only.
  Deviating requires an `OPEN_QUESTIONS.md` note explaining why. The five definition-of-done
  gates live in [`docs/inherited/02-definition-of-done.md`](docs/inherited/02-definition-of-done.md).
- **Always distinguish retriable from terminal errors.** The split is load-bearing from M6
  onward, where durable execution must decide what is worth replaying.
- **Always report a failing gate plainly.** A project reported 80% done with the gaps named
  is more useful than one reported complete that isn't.

## Scope

- **One logical change per commit.** A commit touching schema, API and tests is three
  commits.
- **Do not start the next milestone before the current one's gate is met.** The milestones
  are dependency-ordered; skipping ahead is how a fifteen-project plan collapses.
