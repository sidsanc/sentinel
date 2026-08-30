# OpenTelemetry GenAI conventions — pinned version

Conventions require pinning this, because as of mid-2026 none of the `gen_ai.*` semantic
conventions are marked Stable and frameworks emit several generations of attribute names
simultaneously.

## Targeted

- OpenTelemetry SDK / API: `>=1.28`
- GenAI semantic conventions: **experimental**, as of the 1.28 line.

## Attributes this repo emits

Emitted by hand in `src/sentinel/llm.py`. Nothing else writes `gen_ai.*`.

| Attribute | Meaning |
|---|---|
| `gen_ai.system` | The client library in use (`litellm`) |
| `gen_ai.request.model` | The model asked for |
| `gen_ai.response.model` | The model that actually answered — differs when the fallback fires |
| `gen_ai.request.max_tokens` | The output ceiling |
| `gen_ai.usage.input_tokens` | Prompt tokens |
| `gen_ai.usage.output_tokens` | Completion tokens |

## Our own attributes

Namespaced `sentinel.*` so they can never collide with a future upstream name.

| Attribute | Meaning |
|---|---|
| `sentinel.run_id` | Incident identity, on every span |
| `sentinel.cost_microdollars` | Integer cost of one call |
| `sentinel.latency_ms` | Wall-clock of one call |
| `sentinel.deduplicated` | Whether this delivery was a duplicate |
| `sentinel.total_cost_microdollars` | Running total for the incident |

## The rule

**Normalise at ingest; never trust upstream names.** When a library starts emitting
`gen_ai.usage.prompt_tokens` instead of `input_tokens`, that is handled where traces are
read, not by changing every span in the codebase.

Revisit when the conventions reach Stable, or when the SDK major version moves.
