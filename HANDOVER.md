# Handover

Where things stand **right now**. Not history — that's `BUILD_LOG.md`.
Rewritten at the end of every session. If it disagrees with reality, reality wins and this
file is stale: fix it before doing anything else.

---

**Last updated:** 2026-12-17 · by Claude Opus 5 (Claude Code), PR #7 open: the soak gate now
reads flag state (SEN-3)

## Open right now

**PR #7 is open and awaiting merge** (SEN-3, branch
`sidsanc4998/sen-3-the-quiet-baseline-soak-never-checks-that`): the soak gate reads flag
state. `soak.py`'s first docstring line promised "with nothing injected" and never looked;
a soak against a cluster with a live `adFailure` flag would have passed, because none of the
six signals SEN-1 gated on touch the ad path. Seven signals gate now. `ruff`,
`mypy --strict` (14 files), **223 passed** (up from 181). **Thirteen** gating conditions
break-verified across two rounds. See D-034.

The rule-11 explainer pass on that PR found fourteen things, all addressed in a second
commit on the branch. Two were bugs of the exact class the ticket is about: an
`expected_floor` of 0 parsed clean and *passed the gate* with zero flags read, and the floor
counted entries rather than distinct flags, so eighteen copies of one flag -- or eighteen
entries with no key at all -- cleared an eighteen-flag floor and printed the all-clear
sentence. Three comments claimed things the code did not do, one of them a `Makefile`
comment I wrote in the same change saying the gate "refuses to sample" when it does not.
And nothing tested that `main` read flag state at all: replacing that call with a hardcoded
quiet value left all 212 tests green.

Filed from that pass: **SEN-18** (the floor counts distinct keys and never checks the roster
against the eighteen recorded names, so a chart bump that *renames* a flag keeps the count
and loses the ground truth).

**Demonstrated against a live cluster, 2026-12-17.** SEN-3's "done when" is met. On
`k3d-sentinel` (29/29 pods Running), with `emitRawPii` flipped on and flagd restarted, the
soak **refused**: `QUIET-BASELINE GATE: FAIL on 1 signal(s): flags`, exit 1, while every
other signal was green and the oracle itself said 3/3 SUCCESSFUL. Neutralising the flag term
and re-running against the same injected cluster **passed**, exit 0 — so the counterfactual
D-034 argued from code is now measured. The quiet cluster passed before and after. Four runs
in all; see *Demonstrated against a live cluster* in D-034 for the table and the caveats.

`emitRawPii` was picked precisely because `OPEN_QUESTIONS.md` records it as **not a failure**:
nothing else could have caught it. The cluster was restored and verified byte-identical by
SHA-256, as was `chaos/soak.py`.

**PR #5 is merged** (SEN-1, merge commit `9a7984c`, 2026-12-15): the soak gate now gates on
all six watched signals, and an unreadable reading fails the gate rather than being treated
as quiet. `ruff`, `mypy --strict` (14 files), **181 passed** -- that count is now `main`'s.
All ELEVEN gating conditions break-verified. See D-032.

It went in as a **merge of `main`** (`0748546`), not a rebase -- never force-push a branch
with an open PR. The only conflict was `DECISIONS.md`, where D-033 and D-032 both insert
ahead of D-031; both are kept, newest first. Checked by diffing the result against each
parent: zero deletions against either, so neither entry was rewritten (CONSTRAINTS #14).

The rule-11 explainer pass on that PR found four real things, all fixed in a second commit
on the branch: a falling restart counter reported as having *climbed*, `_cpu_m` rejecting the
valid Kubernetes decimals SEN-2 is about to feed it, a `headroom` kwarg named for the
complement of what it held, and two docstring claims broader than the diff supported. It also
counted the gating conditions and found the first break table covered eight of ten; the two
uncovered were the unreadable branches, which are this ticket's own headline. Now eleven of
eleven.

**PR #6 is merged** (SEN-14, merge commit `b79a6f1`, CI green on `main`): CI now builds the
dev image, runs `mypy --strict` *inside* it, builds the runtime image and asserts it ships
neither `tests/` nor `chaos/`. That job exists because the only working local gate on this
host is `make check-docker`, and nothing checked that the image it runs in still builds --
a missing `COPY chaos ./chaos` broke it on 2026-11-24 and only a human noticed. Also:
`cancel-in-progress` is now off for `main` only, `postgres` is pinned to `16.16-alpine` in
CI *and* compose, `persist-credentials: false` on every checkout, and `actionlint` gates the
workflow file itself. The first three of those were break-verified -- the gate watched to go
red, then restored byte-identical; the other three cannot be (a race on `main`, a pinned
tag, a dropped credential) and D-033 says so rather than implying coverage.

**The race on `main` then happened, on the first occasion it could.** Merging PR #5 and
pushing a doc fix 79 seconds later put two runs on `main` at once:

```
49472341196  9a7984c  created 05:36:24  ended 05:38:21  -> success
49472512267  79a1b0e  created 05:37:43  ended 05:39:51  -> success
```

The second started 38s before the first finished, and the first concluded **success**, not
**cancelled** -- so `9a7984c` is verified by its own complete run. That is the behaviour
`cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}` was added for, observed rather
than argued. It is **not** break-verification: nothing watched it go the wrong way, and the
PR-branch half (a superseded run *should* cancel) is still unobserved. D-033 is left as
written (CONSTRAINTS #14); this is the current state, which is what this file is for.

**PR #4 is merged** (GLA-18, merge commit `89cc940`, CI green on `main`): tests for
`chaos/soak.py` and `chaos/flags.py`, plus the six defects they exposed. **156 passed** at
that point. See D-031.

**CI exists and fires** (GLA-14, merged as PR #3; widened by PR #6): `.github/workflows/ci.yml`
runs `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` and `actionlint` on every
push and PR, and in a second job builds both image stages. Each gate added to it was
break-verified as it landed, except the three D-033 names as unverifiable by construction.
It still does **not** run the cluster gates (`cluster-up`, `probe-route`, `probe-check`,
`soak`) anywhere -- that is **SEN-16**.

**`GROQ_API_KEY` is now set** (2026-12-12), and the preflight job ran for the first time.
Verified by reading the job log rather than its status, because this job is built to go green
either way:

```
OK    primary   groq/openai/gpt-oss-120b  (listed by the provider)
SKIP  fallback  ollama/llama3.2  (Ollama is not reachable -- cannot verify (is it running?))
```

So the primary is now checked against Groq's live API on every run. A dead primary **does**
fail that job -- verified by running it, exit 1, non-strict:

```
$ SENTINEL_PRIMARY_MODEL=groq/openai/model-that-does-not-exist python -m sentinel.preflight
  FAIL  primary   groq/openai/model-that-does-not-exist  (NOT listed by the provider)
  exit=1
```

The hole is narrower and worse: every *could not ask* collapses into a pass. An unset key, an
expired key, a 401, a 429, a Groq outage or a schema change all return `None` from
`_hosted_has` -- `except Exception` at `preflight.py:77` -- which prints SKIP and exits 0.
Verified: `GROQ_API_KEY= python -m sentinel.preflight` -> `SKIP primary`, exit 0. So the day
the key rotates, CI goes green having verified nothing and says nothing about it.
`preflight.py:18-22` names that exact scenario and says `--strict` is the defence; CI is
deliberately non-strict, because strict treats the unreachable Ollama fallback as a failure
too. The flag is too coarse, not wrong. And since nothing is a required check, even a red
preflight does not block a merge. That is **SEN-13**, which also records two stale claims
nearby: `Makefile:120` says
`check-docker-strict` is "What CI runs" (it is not -- nothing invokes it), and
`preflight.py:16` tells CI to run strict, which `ci.yml` explains at length why it does not.

One thing is still NOT done and needs a human:

- **`main` has no branch protection.** Verified: `gh api .../branches/main/protection` ->
  404, and every check on PR #5 reported `isRequired: false` right up to the merge, so
  Linear showed it as "ready to merge" on CI it was not gating on. Make both
  `lint, types, tests` and `image builds, and the gate runs inside it` required.
  Until that is done, everything CI proves is advisory.

Linear: workspace `Glasshouse-project`, project **Sentinel**. Sentinel work now lives in its
own team, **Sentinel (SEN)**, created 2026-12-11. All nine original tickets were moved and
renumbered:

| was | now | |
|---|---|---|
| GLA-15 | **SEN-1** | widen the soak gate -- Done, merged |
| GLA-16 | **SEN-2** | the install "contract" is only a comment |
| GLA-17 | **SEN-3** | soak never checks nothing is injected -- PR #7, open |
| GLA-19 | **SEN-4** | stale numbers inside VERIFIED-BY claims |
| GLA-20 | **SEN-5** | codify the PR format in CLAUDE.md |
| GLA-21 | **SEN-6** | trend Mi/tick divides by the wrong denominator |
| GLA-22 | **SEN-7** | four soak readers untested |
| GLA-14 | **SEN-8** | CI gate -- Done, merged |
| GLA-18 | **SEN-9** | chaos/ tests -- Done, merged |

Filed from SEN-1's explainer pass: **SEN-10** (`namespace_restarts` sums before differencing,
so offsetting restarts cancel), **SEN-11** (break-verification is hand-rolled and thrown away
each time -- make it `make break-verify`) and **SEN-12** (the verdict-to-exit-code hop, the
only part CI observes, is untested). Filed from the secret being set: **SEN-13** (CI still
cannot fail on a dead primary model). Filed from the CI audit that became PR #6: **SEN-14**
(CI hardening -- Done), **SEN-15** (`pip-audit` reports **65 advisories across 7 shipped
packages**; adding the scanner now would mean either a red build on arrival or an ignore list
of 65 CVE ids, and `litellm` is D-005 territory), **SEN-16** (no job anywhere runs the
cluster gates) and **SEN-17** (`pytest` runs with `SENTINEL_TRACES_ENABLED=false`, so the
OTLP path the fallback is supposed to be visible on is never exercised in CI).

**Watch out for this.** Closing the eight misfiled issues in the wrong repo
(`sidsanc/glasshouse`) with `gh issue close --reason "not planned"` propagated through
Linear's GitHub sync and **cancelled SEN-2 through SEN-7**. The mechanism is confirmed: the
one closed `--reason completed` went to Done instead. All six were restored to Backlog the
same session. Deleting the stale Linear attachment does not help if the GitHub issue is
closed first -- unlink before closing, or expect the status to follow.

Work order after SEN-3: SEN-2, SEN-10, SEN-11, SEN-12, SEN-13, SEN-15, SEN-16, SEN-17,
SEN-18, SEN-4, SEN-5, SEN-6, SEN-7.

Old identifiers still resolve -- Linear redirects moved issues' URLs and keeps the old IDs
searchable -- so `[GLA-18]` in commit messages and the GLA references inside D-031 remain
valid. Those are deliberately NOT retro-edited (CONSTRAINTS #14).

## Where we are

**M0 is done. M1's cluster bootstrap is done and merged** — PR #1 landed at `3e253ed` on
2026-11-23. `main` now carries the bootstrap (`chaos/`, the cluster Makefile targets, the
pinned chart), the eighteen-flag record, and design decisions D-023 through D-026.
**M1 itself is not done:** the ruler — injector, oracle, control arms — is unbuilt. That is
the next work, and it is what M1's gate measures. Do not start M2.

The primary score is recovery attributable to the agent on faults with a legitimate
operator remedy (flagd + known-bad deploys), minus a no-op arm, beside a non-LLM baseline.

**Read D-023 before writing any M1 code.** An independent three-vendor design review
(2026-11-20) changed the ruler before it was built: the baseline is now blind, the write
set is three verbs not four, enforcement needs a ValidatingAdmissionPolicy because RBAC
has no field granularity, the oracle moves out of the cluster, and the recovery deadline
is measured rather than chosen. `docs/PLAN.md` is amended; the unresolved items are the
last section of `OPEN_QUESTIONS.md`.

D-024 then added what D-023 had left out, at the user's instruction: `docs/PLAN.md` §11 now
carries the users and jobs, seven numbered non-goals, six trust boundaries, what Sentinel
does when Sentinel is broken, and versioning. The last of those found a real M6 constraint
nobody had written down: **an incident workflow paused at approval for hours cannot have a
new worker deployed underneath it** without non-deterministic replay. M6 owes a named test
for that.

**D-025 answered the prior-art question, and the answer stings.** `SRE-Marathon`
(arXiv 2609.33023, Sep 2026) already does no-action-arm attribution with a non-LLM Runbook
baseline on this same Astronomy Shop. PLAN §1's novelty claim was false and is rewritten.
Its published result matters more than the collision: **a rule-based Runbook scores 33.5
where the best pure LLM agent scores 25.9.** Expect `lift_vs_script` at or below zero and
design for it.

What survives: nothing gates a *rollback* on an independent probe (2 of 23 OSS projects
verify at all, none acts on it); enforcement that survives a stolen token; no benchmark
measures a human-gated operator; and a difference of binary recovery rates with Wilson
intervals, where the published numbers carry none.

**D-026 settled the Argo Rollouts question: write our own probe.** A standalone
`AnalysisRun` really is reconciled with no owner check, and a `job` provider turns an exit
code into a verdict — both undocumented, both read from source, **neither run here.** But
the controller and its providers live *inside* the cluster, which is the failure domain
D-023 moved the oracle out of, and the automatic revert belongs to the `Rollout` controller,
not to the run. Taken instead, and new to the plan: **three-valued verdicts** with
`Inconclusive` pausing for a human, and **a verdict as N measurements** with a tolerated-
failure count rather than one sample. Do not install Argo Rollouts.

**The oracle now has a route out of the failure domain (D-028), and a PR is open for it:**
branch `m1-probe-route`. `host:18080 -> k3d serverlb -> traefik -> frontend-proxy`, so the
control plane is out of the probe's path. A self-check canary in namespace
`sentinel-probe` tells `FAILED` from `INCONCLUSIVE`, which is what makes the no-op arm
trustworthy. All three verdicts were forced live; the named invariant is break-verified;
`chaos/` is now inside ruff and mypy. **The oracle itself is still unwritten** — no
checkout transaction, no SLO thresholds, no measured per-class deadline.

**The rig's install is now a contract (D-029), and the injector has a decided mechanism
(D-030).** `chaos/values-m1.yaml` pins four overrides and `up.ps1` fails if it is missing.
The three open items from 2026-11-23 are **closed**: the LB binds loopback again, the load
generator is gone from the chart rather than scaled to 0, and flagd finally has a CPU
limit. `flagd-ui` is **not installed** — it was an unauthenticated writer to the fault
ground truth whose writes no audit log could see. Read flags with `make flags`.

## READ THIS BEFORE MEASURING ANYTHING

1. **To inject a fault, editing the ConfigMap is not enough.** Flip a flag with
   `kubectl -n otel-demo edit configmap flagd-config`, then
   `kubectl -n otel-demo rollout restart deploy/flagd`. Verified 2026-11-24: the edit
   alone **never** propagates — flagd reads a copy the `init-config` initContainer makes
   into an emptyDir at pod start. Confirm with `make flags`, which asks flagd itself over
   OFREP and cannot write. If an injected fault seems to do nothing, check this first.
2. **That restart is itself a disturbance, and the oracle has no settle gate yet.** A
   flagd restart is the exact trigger for the HTTP/2 `SETTINGS`-frame pathology below, and
   every flag-evaluating service blips while flagd is down. So every trial currently opens
   with a perturbation that is not the fault being measured. **Do not score a run until
   the oracle waits for flagd `Ready` *and* an OFREP read confirming the new variant.**
   Logged in `OPEN_QUESTIONS.md`.
3. **After a `k3d cluster stop`/`start`, flagd still does not recover by itself.** Its
   HTTP/2 handshakes fail (`timeout waiting for SETTINGS frames`) and every service that
   evaluates a flag blocks. The 2026-11-24 CPU limit means it can no longer take ~3 cores
   and the whole node with it, so the *blast radius* is bounded — **the pathology is not
   fixed.** Still the remedy:
   ```bash
   kubectl --context k3d-sentinel -n otel-demo rollout restart      deploy/flagd deploy/product-catalog deploy/fraud-detection
   make probe-check && make flags
   ```
   **`Running` pods and a `Ready` node are not evidence this demo works**, and neither is
   `GET /` — it was 12/12 in the same minute `/api/products` was 0/12. Check
   `/api/products`.
4. **opensearch: the 2Gi raise POSTPONES the OOMKill, it does not fix it.** Measured
   over a 35-tick soak: RSS 1249Mi -> 1284Mi, **+64Mi/hour** and still climbing. It is
   already above the old 1100Mi limit, which is why it was being killed; with 764Mi of
   headroom left it would reach 2Gi in **~12 hours**, and the old kill cadence was about
   one a day. Zero restarts in 35 minutes is consistent with that and proves nothing.
   **Any scored run longer than a few hours must watch `opensearch-0`'s restart count**,
   or opensearch needs a real decision (retention, heap, or disabling it for M1 runs).
   Logged in `OPEN_QUESTIONS.md`.

**Next action:** M1's injector, then the real oracle (checkout transaction + measured
thresholds) in the three-valued vocabulary, then the blind baseline arm, per D-023.
Read SRE-Marathon's Appendix G before building the baseline (D-025) — its Runbook is
what the blind arm should be modelled on, and reading prior art is now an M1
prerequisite, not an M5 chore.

## What runs

```bash
make up                  # Postgres + Jaeger + API, then migrations
make check-docker        # lint + mypy --strict + preflight + 53 tests   <- use this
make cluster-up          # k3d sentinel + otel-demo 0.42.6 WITH chaos/values-m1.yaml
make shop-forward        # store :8080. NOT a measurement path; /feature/ is 503 now
make probe-route         # the oracle ingress + self-check canary
make probe-check         # verify the route without the API server (3-valued)
make flags               # read flagd flag state (read-only; the fault ground truth)
make cluster-down        # delete the k3d cluster
make fallback-rate       # share of answers in the last 24h served by the FALLBACK model
make smoke               # one alert end to end
```

k3d cluster `sentinel` and helm release `otel-demo` (namespace `otel-demo`, context
`k3d-sentinel`, API `https://127.0.0.1:6550`) were **deployed** this session. Flag
names are in `OPEN_QUESTIONS.md`. A `make shop-forward` may still be running.

## What to watch out for

- **Never helm-install onto `docker-desktop`.** `chaos/up.ps1` refuses any context
  other than `k3d-sentinel`. The first create's native-exit miss did exactly that.
- **Starting Docker Desktop repoints kubectl to `docker-desktop`.** It happens on every
  Docker start, silently. Cluster Makefile targets now pass `--context $(KUBE_CONTEXT)`;
  any new kubectl call must too. Check with `kubectl config current-context` before
  trusting a bare `kubectl`.
- **`host.docker.internal` is not the k3d API on this host.** Use `127.0.0.1:6550`.
- **`make fallback-rate` is the dead-primary check.** Comparing `model` to the request
  name is not a check.
- **The test suite refuses to run against the dev database.** It uses `sentinel_test`.
- **Use `make check-docker`, not `make check`.**
- **Docker Desktop is usually not running.** Start it and allow ~20–80 s before `make up`.
- **PowerShell mangles JSON passed to `curl.exe -d`.** Send the body from a file.
- `.env` is gitignored and holds `GROQ_API_KEY`. Name yourself in `DECISIONS.md`.
- **Do not create `src/harness/`** without an import-linter contract in the same commit.

## In progress

**M1, bootstrap merged, the ruler unbuilt.** Remaining M1 PRs, each its own: the fault
injector; the SLO oracle (outside the cluster, three-valued per D-026); the no-op and
**blind** baseline arms (D-023); `ground_truth` role + down-migration; the leakage scanner
(including retrieval); the apiserver audit policy as an outside witness; measured
per-class recovery deadlines with sample and tolerated-failure counts (D-026); Chaos Mesh
(infra only, never scored); RCAEval manifest then adapter. Hours in `docs/HOURS.md`.
**From M1, major work goes through PRs** (D-021). Each PR gets an explainer pass in
the body.

## Needs a human

- **`SPEC.md` still needs one line**, and it is "never edited by a coding agent": under
  *Failure scenarios*, add *model failure then retry → the retry is investigated, not
  deduplicated*. M0 is closed with this named gap.
- **The profile claims "Sentinel — 65% top-3 on RCAEval".** That number does not exist
  yet and no run has produced it. It violates CONSTRAINTS #1 and should come out until a
  scored run exists.
- **`.gitattributes` (`* text=auto eol=lf`) is still unapplied**, so git warns on every
  commit. Adding it renormalizes every file in one commit — a deliberate choice to make,
  not to slip into another change.

## Next

Finish M1's gate before starting M2. Chaos Mesh next, still not as scored recoveries.
Confirm the RCAEval RE2-OB / RE3-OB manifest before writing a loader.

## Read these first, in this order

| File | For |
|---|---|
| `CLAUDE.md` | The working agreement; loads automatically |
| `docs/PLAN.md` | v2.1 — M1 is the ruler |
| `BUILD_LOG.md` (latest entries) | What broke, including k3d on this host |
| `docs/EXPLAIN-M0.md` | How the current system works |
| `CONSTRAINTS.md` | What you must not do |
| `DECISIONS.md` | D-010 to D-031 |
| `ROLLBACK.md` | How to undo what you are about to do |
