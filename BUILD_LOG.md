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
