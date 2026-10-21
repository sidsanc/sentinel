# M0 explained, in plain words

This document assumes nothing. If a word looks like jargon, it is defined here the first
time it appears. Read it beside the code.

---

## 1. What you have after M0

A small web service. You send it an alert. It saves the alert, asks a language model what
might be wrong, saves the answer and what the answer cost, and sends you the result.

That is all. It is not clever. **It is not supposed to be clever yet.**

The reason to build something this thin first has a name: a **walking skeleton**. You
build the thinnest possible version that touches every part of the system, end to end,
and you make it work. Then you thicken it. The alternative — building the database layer
perfectly, then the model layer perfectly, then the API — leaves you with three good
pieces that have never spoken to each other, and the day you connect them is the day you
find out your assumptions were wrong.

---

## 2. The map: what each file is for

| File | What it does | Think of it as |
|---|---|---|
| `docker-compose.yml` | Starts Postgres and Jaeger | The building your app lives in |
| `migrations/001_init.sql` | Creates the database tables | The filing cabinet's shape |
| `src/sentinel/config.py` | Reads settings from environment variables | The settings menu |
| `src/sentinel/errors.py` | Defines the two kinds of failure | The vocabulary for "what went wrong" |
| `src/sentinel/models.py` | Defines the shape of the data | The forms you fill in |
| `src/sentinel/db.py` | Opens and hands out database connections | The phone line to storage |
| `src/sentinel/queries.py` | Every SQL statement, named | The list of things you can ask storage |
| `src/sentinel/llm.py` | The only place that talks to a model | The one door to the AI |
| `src/sentinel/telemetry.py` | Sets up tracing and logging | The security cameras |
| `src/sentinel/api.py` | The HTTP routes and the pipeline | The front desk |
| `src/sentinel/migrate.py` | Applies the SQL files in order, skipping `*.down.sql` | The renovation crew |
| `src/sentinel/preflight.py` | Asks each provider whether the configured model exists | The locksmith checking the keys |
| `tests/` | Proves the invariants hold | The building inspector |

**"Binding"** — the word you asked about — just means how these files find each other.
In Python it is imports. `api.py` says `from sentinel.llm import complete`, and now the
front desk can use the door to the AI. There is no magic framework wiring, no dependency
injection container, no config file listing components. If you want to know what talks to
what, read the import lines at the top of each file. That is deliberate.

---

## 3. Follow one request, all the way through

You run `make smoke`. Here is everything that happens.

### Step 0 — the request arrives

```
POST /alerts
{"source":"prometheus","service":"checkout","severity":"critical",
 "summary":"p99 latency above 2s for 5 minutes"}
```

**What is an API?** An agreement about messages. "If you send me this shape at this
address, I will do this and reply with that shape." `POST /alerts` is the address.
The JSON is the shape.

### Step 1 — the data is checked at the door

FastAPI hands the JSON to `AlertIn` in `models.py`. `AlertIn` is a **Pydantic model**: a
class that describes what valid data looks like. Summary must be a non-empty string under
2000 characters. Severity must be one of three words.

If the data is wrong, the request stops here with a `422` and a message naming the bad
field. Nothing else in the system ever has to wonder whether `service` might be `None`.

This is called **validating at the boundary** — check once, at the edge, then trust it
everywhere inside.

`run_id` is **not** a caller-supplied UUID. It is derived from the alert's own identity:
`(source, fingerprint, starts_at)`. The same firing alert, resent, hashes to the same id.
A caller-invented UUID would make every Alertmanager retry look new. That choice matters
in step 3.

### Step 2 — a span opens

```python
with get_tracer().start_as_current_span("alert.handle") as span:
```

A **span** is a stopwatch with a label and a bag of notes attached. It starts here and
stops when the block ends. Spans nest inside each other, so the model call's span sits
inside this one.

The collection of nested spans for one request is a **trace**. Jaeger draws it as a
waterfall — horizontal bars showing what ran when and for how long. When something takes
four seconds and you do not know why, the trace tells you which bar is wide.

You are building this now, before it is useful, because at M5 four agents run at the same
time and the trace becomes the only sane way to see what happened.

### Step 3 — the alert is saved (and duplicates collapse)

```sql
insert into alerts (...) values (..., 'investigating', lease_until)
on conflict (run_id) do nothing
returning id, created_at
-- if that inserted nothing, a second statement may take over a stranded row:
update alerts set status = 'investigating', ...
where run_id = $1 and (status = 'received' or lease expired)
```

The `run_id` column is `unique`. A new alert is written as `investigating` with a short
lease. If a row with this `run_id` already exists, the insert does nothing, and a second
statement asks: is this finished, in flight, or stranded after a failed model call?

**Why this matters.** Alert systems retry. Prometheus Alertmanager re-sends a firing alert
on a repeat interval. Webhooks are "at-least-once" — they promise to deliver, and may
deliver twice. Without an identity key, one flapping alert becomes fifty incidents and
fifty paid model calls. Without a status, a retry after a *failed* model call is treated
as "already handled" and the model is never asked again.

This property is called **idempotency**: doing the thing twice has the same effect as
doing it once. `run_id` is the **idempotency key**, and it is derived from the alert, not
supplied by the caller.

The connection is then **released** before the model is asked. A model call takes seconds;
the pool has ten connections. Holding one per in-flight alert would make the database,
not the model, the concurrency limit. If the model call fails, the row is handed back to
`received` so the next delivery can claim it.

### Step 4 — the model is asked

`complete()` in `llm.py`. Every model call in this entire project goes through this one
function, forever. Five things must happen on every call, and you will forget some of them
if there are five call sites:

1. **`max_tokens`** — a ceiling on the answer's length. Without it, a model can generate
   until it decides to stop, and you pay for all of it. A **token** is roughly ¾ of a
   word; it is the unit models read, write, and bill in.
2. **`timeout`** — a ceiling on waiting. Without it, a hung provider holds your worker
   forever.
3. **`fallbacks`** — a second model to try if the first fails. This is one line and it is
   the entire "model routing" layer at M0.
4. **cost capture** — see step 5.
5. **a span** — so the call appears in the waterfall.

**What is LiteLLM?** An adapter. Providers all have different SDKs and different response
shapes. LiteLLM gives you one function and one shape, and you name models as
`"provider/model"`. Swapping a hosted model for a local one becomes an environment
variable instead of a code change.

**Errors.** Providers raise many exception types. `llm.py` sorts them into exactly two:

- **`RetriableError`** — might work next time. Rate limit, timeout, connection dropped.
- **`TerminalError`** — will fail identically next time. Bad request, bad credentials.

This split looks fussy at M0 and becomes load-bearing at M6, where the durability layer
must decide what is worth replaying. Retrying a terminal error just burns money in the
same shape.

The function returns `LlmResult` — our shape, not the provider's. `model=` is the model
that *actually answered*, which may be the fallback. `fallback_used` is an explicit flag
for that fact, because comparing model names is not reliable: a healthy Groq primary
already answers under a different prefix than the request. Empty completions and a
`finish_reason` of `length` are treated as terminal, not as a hypothesis.

### Step 5 — the attempt and its cost are recorded

```sql
insert into investigations (run_id, model, hypothesis, prompt_tokens,
                            completion_tokens, cost_microdollars, cost_source,
                            latency_ms, outcome, finish_reason, fallback_used)
```

Failed attempts are recorded too, with a null cost if the provider never billed. Unknown
cost is distinct from free: `cost_microdollars` is nullable, and `cost_source` says
whether the number came from LiteLLM, was known-zero (the local model), or unknown.

**Microdollars.** Cost is stored as an integer where 1,000,000 = $1.00. Not a float.
Floating-point numbers cannot represent most decimal fractions exactly, so summing
thousands of them drifts. At M9 you run thousands of calls in a benchmark; a drifting
total is a wrong number in your README. Store integers, divide only when displaying.

**Why a separate table.** One alert may produce several investigation attempts later —
a retry, a second hypothesis, a re-run after a code change. Alert and attempt are
different things with different lifetimes, so they are different tables. The
`on delete cascade` means deleting an alert removes its attempts, which is what you want.

### Step 6 — the total is read back and returned

`SELECT_RUN_COST` sums the microdollars for this run. That number goes in the response and
onto the span.

**This is the M0 gate**: you can point at one request and say what it cost in dollars.

---

## 4. Words you will keep meeting

**Pipeline** — a fixed sequence of steps data passes through. M0's pipeline is: validate →
claim → (release the connection) → ask model → record or release → respond. It is written
as plain Python statements in `api.py` because with a handful of steps, that is the
clearest thing it can be.

**State** — the information that persists between steps. M0 barely has any: the alert row,
and the result variable. At M3 that changes completely. When an agent loops — think,
call a tool, look at the result, think again — something must hold "what have I learned so
far, what have I tried, how many turns have I taken." That is agent state, and it is why
M3 introduces LangGraph, which makes state an explicit typed object rather than variables
scattered through a function.

**State machine** — a system with named states and defined moves between them. M0 already
has a small one: `received → investigating → investigated`, and back to `received` if the
model call fails. M3 adds the diagnosis loop; M6 makes the whole incident survive a crash.

**Orchestration** — deciding what runs when, and what happens on failure. At M0 this is
"the order of the lines in `api.py`." At M5 it is a supervisor fanning work out to four
agents in parallel and combining the results.

**Tooling** — functions an agent is allowed to call to affect or observe the world. M0 has
none: the model gets a sentence and replies with a sentence. M2 adds real tools — query
Prometheus, search logs, read recent deploys — with typed inputs and outputs.

**Semantics** — what a name is agreed to *mean*. `gen_ai.usage.input_tokens` is a name from
the OpenTelemetry GenAI conventions; using their name rather than inventing `my_tokens`
means other tools can read your traces without translation. See `docs/otel-version.md` for
why we pin a version.

**Evals** — tests for behaviour that is not exactly reproducible. A normal test asserts
`2 + 2 == 4`. A model asked the same question twice may answer differently, so you cannot
assert on the exact text. Instead you build a set of cases with known-correct answers and
measure *what fraction* it gets right. That percentage is an eval score. M0 has no evals
because M0 has no intelligence to evaluate. M1 brings in a published benchmark; M3 produces
your first score; M10 compares it to published baselines.

**Trace / span / waterfall** — see step 2.

**Idempotency** — see step 3.

---

## 5. What is deliberately missing

| Missing | Arrives at | Why not now |
|---|---|---|
| Real telemetry to read | M1 | You need a system that breaks before you can diagnose one |
| Tools the model can call | M2 | Tools are useless with nothing to query |
| An agent loop and state | M3 | Needs tools to loop over |
| Retrieval and memory | M4 | Needs a baseline to improve on |
| More than one agent | M5 | Needs a single agent that works first |
| Surviving a crash | M6 | Needs something worth resuming |
| A user interface | M7 | Needs something worth watching |
| The cloud cluster | M8 | Needs something worth deploying |
| Policy, redaction, routing | M9 | Needs actions worth restricting |
| Benchmark scoring | M10 | Needs everything above |

If you feel the urge to jump ahead, that table is the argument against it. Each row needs
the rows above it.

---

## 6. Check it yourself

```bash
cp .env.example .env      # then put a real GROQ_API_KEY in it
make up                   # Postgres + Jaeger + API, then migrations
make smoke                # send one alert
```

`make up` starts the API. There is no `make dev`. You should get JSON back with a
hypothesis, a token count, `total_cost_microdollars`, and `fallback_used`. Then:

1. Open `make trace` → the Jaeger UI → service `sentinel` → Find Traces. Click your
   request. You will see `alert.handle` with `llm.complete` nested inside it. Note how much
   of the total time is the model call. It will be nearly all of it.
2. Run `make smoke` twice with the *same* `fingerprint` and `starts_at` and confirm the
   second reply says `"deduplicated": true` and the cost did not double.
3. Break `GROQ_API_KEY` on purpose, make sure `ollama pull llama3.2` has been run, and
   send another alert. It should still answer — from the fallback. The response and the
   span both set `fallback_used: true`. `make fallback-rate` should now be non-zero.

Number 3 is the most important thing in this milestone. Most people never see their
failover actually fire.

---

## 7. Honest limitations of M0

- The "hypothesis" is worthless. The model gets one sentence and no data. This is expected
  and is fixed at M3.
- Cost for local models is zero, correctly — but LiteLLM's cost data for hosted models is
  an estimate from a price table, not a bill. Treat it as accurate to within a few percent.
- There is no retry on `RetriableError`; the caller is told to retry. Automatic retry with
  backoff belongs with the durability layer at M6, not scattered here.
- Nothing is authenticated. Do not expose this to a network you do not control.
