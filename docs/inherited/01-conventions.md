# Conventions

Applies to every repo. Deviating requires a note in `OPEN_QUESTIONS.md` explaining why.

---

## Language and tooling

| Concern        | Choice                                    | Notes |
|----------------|-------------------------------------------|-------|
| Language       | Python 3.12                               | Type hints everywhere, no exceptions |
| Packaging      | `uv`                                      | `uv sync`, `uv run`. No poetry, no pip-tools |
| Formatting     | `ruff format`                             | Line length 100 |
| Linting        | `ruff check`                              | Rules: `E,F,I,N,UP,B,SIM,ASYNC,S` |
| Types          | `mypy --strict` on `src/`                 | Tests may be looser |
| Tests          | `pytest` + `pytest-asyncio`               | |
| Test infra     | `testcontainers`                          | Real Postgres/Redis, never mocks for the store |
| DB driver      | `asyncpg` directly                        | No ORM. Hand-written SQL in a `queries.py` |
| Migrations     | Plain numbered `.sql` files + a runner    | No Alembic. `migrations/001_init.sql` |
| HTTP           | `httpx` (async)                           | |
| API framework  | `FastAPI`                                 | Only where a spec calls for a service |
| Tracing        | `opentelemetry-sdk` + OTLP exporter       | |
| Config         | `pydantic-settings`, env vars only        | No config files, no hardcoded values |

## Async

Everything I/O-bound is `async`. Do not mix sync and async database calls in one
codebase. If a library is sync-only, wrap it in `asyncio.to_thread` at the boundary and
keep the rest async.

## SQL

- Hand-written, in `src/<pkg>/queries.py`, as module-level constants.
- Every query is named and commented with what it guarantees.
- Use explicit column lists. Never `SELECT *`.
- Every table has: `id`, `created_at timestamptz not null default now()`.
- Every mutable row has `updated_at timestamptz not null default now()` and a trigger.
- Money and token counts are `bigint` (integer units), never floats.
- Timestamps are `timestamptz`, always UTC, never naive.

## Errors

- Define one exception hierarchy per package, rooted at `<Pkg>Error`.
- Distinguish **retriable** from **terminal** errors explicitly. This distinction is
  load-bearing in several specs — a retriable error may be re-attempted, a terminal one
  must not be.
  ```python
  class LedgerError(Exception): ...
  class RetriableError(LedgerError): ...
  class TerminalError(LedgerError): ...
  ```
- Never catch bare `Exception` except at a top-level boundary where you immediately log
  and re-raise or convert.
- Error messages state what failed, what was expected, and what to do. No apologies.

## Logging and tracing

- `structlog` for logs, JSON output.
- Every log line carries `run_id` when one exists.
- OpenTelemetry spans around: every model call, every tool call, every database
  transaction that holds a lock.
- Span attributes follow the OTel GenAI conventions where they exist. **Note:** as of
  mid-2026 none of the `gen_ai.*` conventions are marked Stable, and frameworks emit
  several generations of attribute names at once. Pin the version you target in
  `docs/otel-version.md` and normalize at ingest rather than trusting upstream names.

## Testing

Three layers, all required:

1. **Invariant tests** (`test_invariant_*.py`) — one per invariant in the spec. Each
   must fail if the invariant is removed from the code. Verify this by actually
   breaking the code once and watching the test fail.
2. **Failure-injection tests** (`test_failure_*.py`) — kill a worker mid-operation,
   expire a lease, return a 429, time out a call, corrupt a payload. These are the
   tests that prove the project's value.
3. **Property tests** where the logic is stateful — use `hypothesis` for the ledger,
   the budget tree, and the task state machine.

Never mock the datastore. Use `testcontainers` and a real Postgres. Mocking the store
hides exactly the bugs these projects exist to prevent.

## Benchmarks

`bench/run.py` produces the README number. It must:
- Run from a clean database.
- Print a single-line summary and write `bench/results.json`.
- Be deterministic in its inputs (fixed seed, fixed dataset) even when the model is not.
- Record the model name and date alongside the number, because the number will drift.

## Commits

```
<area>: <what changed>

<why, if not obvious>
```
Areas: `ledger`, `tasks`, `budget`, `governor`, `log`, `gateway`, `rag`, `graph`,
`evals`, `docs`, `ci`, `bench`.

One behavior per commit. A commit that touches the schema and the API and the tests is
three commits.

## Model calls

- Never hardcode a model name in library code. It comes from config.
- Every model call goes through one function so tracing, budget, and retries are
  applied in one place. Never call the provider SDK directly from business logic.
- Set `max_tokens` explicitly on every call. Unbounded generation is a bug.
- Set a per-call timeout. Default 60s, configurable.
