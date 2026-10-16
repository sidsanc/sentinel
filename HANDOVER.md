# Handover

Where things stand **right now**. Not history — that's `BUILD_LOG.md`.
Rewritten at the end of every session. If it disagrees with reality, reality wins and this
file is stale: fix it before doing anything else.

---

**Last updated:** 2026-10-15 · by Claude Opus 5 (Claude Code)

## Where we are

**The plan is v2** (`docs/PLAN.md`, D-008): eleven milestones, verified recovery as the
primary score, a governed state ledger, and a cloud milestone at M8. v1 is kept at
`docs/PLAN-v1.md`.

**M0 is complete**, and now honestly so — all five DoD gates pass, including Gate 5, which
was previously claimed but unmet (the repo had no `CLAUDE.md`). The M0 gate is met at
**$0.000178**, cross-checked in the API response, the `investigations` row and the Jaeger
span.

**The tree is clean.** Six weeks of uncommitted work landed in eight commits on 2026-10-15.

**M1 has not started.** No v2 code exists: `src/harness/`, `mcp/`, `chaos/`, `console/`,
`deploy/` and `.github/workflows/` are all still absent.

## What runs

```bash
make up            # Postgres + Jaeger + API, then migrations
make check-docker  # lint + mypy --strict + preflight + 7 tests   <- use this, not `make check`
make preflight     # do the configured models actually exist?
make smoke         # one alert end to end
make trace         # Jaeger UI at :16686
```

## What to watch out for

- **Use `make check-docker`, not `make check`.** Windows Application Control blocks
  `tiktoken` (imported by LiteLLM) and the `mypy` binary on the host. The container is
  unaffected; `make check` is for Linux and CI.
- **Docker Desktop is usually not running.** Start it and allow ~20–80 s before `make up`.
- **A dead primary model is invisible.** The fallback absorbs it and you still get
  `200 OK`. Check the `model` field in the response, never the status code. `make preflight`
  catches it first.
- **Test the clean-clone path with `.env` renamed.** A default that is always overridden is
  never exercised — that is exactly how the dead model survived six weeks in `config.py`.
- `.env` is gitignored and holds `GROQ_API_KEY`. `.env.example` lists every variable.
- More than one agent works in this repo. Record which, in `DECISIONS.md` — an
  unattributed, unverified change already shipped a broken model once (D-005).

## In progress

Nothing. Clean tree, M0 closed, v2 committed.

## Next

1. **Settle the two decisions that block M1**, both in `OPEN_QUESTIONS.md`:
   - the RCAEval subset — leaning the OTel-Demo-derived one, for continuity with the live
     cluster;
   - **the SLO thresholds for the recovery oracle** — error rate and p95 latency over what
     window. These define the primary score, so they are the most consequential numbers in
     v2. Too tight and natural noise reads as an outage; too loose and a bad fix passes.
2. **M1 — the ruler.** k3d + the OpenTelemetry demo + Prometheus/Loki/Tempo/Collector; a
   Chaos Mesh injector over six fault classes; the recovery oracle; the `ground_truth`
   ledger; the RCAEval loader. Gate: for every fault class the probe detects breakage *and*
   recovery reliably over five injections.
3. M1 draws the first `src/harness/` seam — the oracle and eval scaffolding are harness, the
   injector is domain. `src/harness/` must never import from `src/sentinel/`.
4. Before writing any M2 tool, `curl` the API it wraps and confirm the response shape. See
   the Groq lesson in `BUILD_LOG.md`.

## Read these first, in this order

| File | For |
|---|---|
| `CLAUDE.md` | The working agreement; loads automatically |
| `docs/EXPLAIN-M0.md` | How the current system works, from first principles |
| `docs/PLAN.md` | The eleven milestones and the seven layers (v2) |
| `CONSTRAINTS.md` | What you must not do |
| `DECISIONS.md` | Why things are the way they are, and who decided |
| `ROLLBACK.md` | How to undo what you are about to do |
| `BUILD_LOG.md` | What broke before, so you don't rediscover it |
