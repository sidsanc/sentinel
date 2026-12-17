# Decisions

Why things are the way they are — and **who decided**.

Code shows what changed. This shows why. Newest first.

## The attribution rule

Every entry names the agent or person that made the call, and whether it was **verified**
or merely **written**. This is not bookkeeping for its own sake: a change made by one
agent, committed without verification, and inherited by another agent as fact is exactly
how the wrong model shipped on 2026-08-30. See D-006.

Format:

```
## D-00N — Title
**Decided by:** <model / agent / person>   **Date:** YYYY-MM-DD
**Verified by:** <how it was proven, or NOT VERIFIED>
**Status:** active | superseded by D-00X
```

---

## D-034 — The quiet-baseline gate finally reads the thing it calls ground truth

**Decided by:** Claude Opus 5 (Claude Code), closing SEN-3
**Date:** 2026-12-17
**Verified by:** **VERIFIED BY RUNNING.** `make check-docker` green: `ruff check` and
`ruff format --check` clean, `mypy --strict src chaos` → *Success: no issues found in 14
source files*, full suite in the container → **223 passed** (up from 181). **Thirteen**
gating conditions break-verified against a named test across two rounds, every file restored
byte-identical by SHA-256. **Then demonstrated against a live k3d cluster** on
2026-12-17 — see *Demonstrated against a live cluster* below, which is the one thing this
entry originally said it could not claim.
**Status:** active

### What was wrong

`chaos/soak.py`'s first docstring line is *"with **nothing injected**, does the rig stay
quiet?"* It never read flag state. Flag state **is** the fault ground truth (D-030).

A soak against a cluster with a live `adFailure` flag **would have passed**, and would then
have been used to set the SLO thresholds every later measurement is scored against. None of
the six signals SEN-1 widened the gate to watch touch the ad path — the probe hits `/` and
the canary path. `chaos/flags.py` existed and did exactly the read needed; the soak did not
call it.

**Said as a counterfactual, not as history.** No soak was ever run against an injected
cluster; the only one on record (`BUILD_LOG` 2026-11-23, 35 ticks) ran on the fresh all-off
install. The inference is from the code — the old predicate had no flag term at all, and an
injection predating the soak leaves both restart counters flat — and it is sound, but
CONSTRAINTS #1 cuts both ways and "passed" in the past tense is a claim about a run. This
entry said "passed" in three code sites and here until the explainer pass caught it.

**That counterfactual is now history, and the paragraph above is left as written.** Run C
below *is* a soak against an injected cluster with the flag term removed, and it passed. The
paragraph stays because it was honest when written and because what it was guarding against
— "passed" in the past tense about a run nobody made — is the habit this file exists to
break. It is now true in the past tense, and the evidence is named.

The second half is subtler and is the part worth recording. `flags.py` already refused to
call **zero** flags a quiet baseline. It happily called **three** one. Every flag that loaded
really was `off`, so the reassuring sentence was *true of what was read* and silent about the
fifteen that were not — one of which is `adFailure`. "Every flag I can see is off" is not the
claim "every flag is off", and only one of those two is scoreable.

That mattered doubly because `BUILD_LOG`'s own evidence — *"`make flags` on the fresh
install: 18 flags, all off"* — is indistinguishable in output from a partial load.

### What changed

Seven signals gate now, not six.

| Where | Condition |
|---|---|
| `soak.py` | any flag not `off` fails the gate: something **is** injected |
| `soak.py` | fewer flags than the chart's floor fails it: the absent ones are unknown, not off |
| `soak.py` | flag state that cannot be read fails it — D-031's rule reaching its last exempt signal |
| `flags.py` | the exit code compares against a **floor**, not against emptiness |
| `flags.py` | the quiet-baseline sentence is unreachable on a partial answer |

`evaluate_gate` takes `flags` as a **required** keyword argument, with no default. Every
candidate default is wrong: `"quiet"` lets a forgotten call site certify a baseline it never
checked, which is precisely the bug being fixed. Required means `mypy --strict` names every
caller that has not decided, and it is why eighteen existing call sites in `tests/test_soak.py`
now state what they assume.

### How the two files talk, and why that shape

`soak.py` reads flag state by running `python chaos/flags.py --json` as a subprocess, at tick
0, once.

* **Not an import.** `chaos/` is deliberately not a package.
* **Not a reimplementation.** `flags.py` owns the port-forward, the OFREP contract, the
  chart's flag floor and the active/off rule. One copy of each.
* **The envelope carries the floor and the active/off verdict already decided.** A reader
  holding its own copy of "18" could drift from this one with neither side obviously wrong,
  and a reader re-deriving *active* would rewrite `partition_flags`' rule — that an
  **unreadable variant counts as ACTIVE** — as `variant == "on"`, silently inverting it.
  `flag_failures` is likewise a function rather than an inline block, because `main` needs
  the same verdict at tick 0 to warn, and two copies of "what counts as injected" is the same
  mistake one scope smaller.

### Break-verification

Six conditions, each neutralised alone, the **named** test watched to go red, both files
restored and confirmed byte-identical by SHA-256:

| Condition neutralised | Named test that went red |
|---|---|
| `if flags.error is not None:` | `test_invariant_unreadable_flag_state_fails_the_gate` |
| `if flags.active:` | `test_invariant_a_live_flag_fails_the_quiet_baseline_gate` |
| `if flags.total < flags.expected_floor:` | `test_invariant_a_short_flag_list_fails_the_gate` |
| `failures += flag_failures(flags)` *(the original bug, restored)* | `test_invariant_a_live_flag_fails_the_quiet_baseline_gate` |
| `flags.py`'s floor in `exit_code_for` | `test_invariant_a_short_flag_list_does_not_exit_zero` |
| `flags.py`'s suppression of the quiet sentence | `test_invariant_a_short_flag_list_is_not_called_the_quiet_baseline` |

Round two, after the explainer pass, same discipline:

| Condition neutralised | Named test that went red |
|---|---|
| `if floor <= 0:` in `from_json` | `test_invariant_a_malformed_flag_envelope_is_unreadable_not_quiet` |
| `if total < 0:` in `from_json` | `test_invariant_a_malformed_flag_envelope_is_unreadable_not_quiet` |
| `distinct_keys` in `exit_code_for` | `test_invariant_duplicate_entries_cannot_clear_the_floor` |
| `distinct_keys` in `render` | `test_invariant_keyless_entries_cannot_clear_the_floor` |
| `read_flag_state` being called by `main` **at all** | `test_invariant_main_fails_the_run_when_a_flag_is_live` |
| the tick-0 warning | `test_invariant_main_fails_the_run_when_a_flag_is_live` |
| `summarise`'s UNREADABLE diagnosis line | `test_invariant_main_fails_the_run_when_flag_state_is_unreadable` |

**The harness proved it could see green first.** Before any break it ran all six named tests
unmodified and required exit 0 from each. SEN-1's harness reported eight conditions
unenforced because its matcher was broken; a matcher broken the other way produces six
confident rows having verified nothing, and nothing in the output distinguishes that from
this. Step 1 is the only thing that does.

### Corrected before merge, after the rule-11 explainer pass

An explore agent that did not write the feature walked the diff and found fourteen things.
This entry was written before that pass and is corrected here rather than superseded, because
it has never been on `main` and nothing has inherited it; D-032 was corrected the same way for
the same reason. Everything below was confirmed by running before being changed.

**Two bugs, both of the exact class this entry is about — a gate reporting quiet.**

* `expected_floor` was type-checked and not range-checked. `{"total": 0, "active": [],
  "expected_floor": 0}` parsed clean and **passed the gate**: `total < floor` is false for
  every total when the floor is zero, including zero. That is literally "flagd returned
  nothing, and the gate certified a quiet baseline" — the state `flags.py` calls the most
  dangerous output it can produce — reachable through the envelope rather than through flagd.
  `from_json`'s own docstring argues that trusting the envelope's *shape* turns "I did not
  understand" into "the answer was empty"; trusting its *values* is the same argument one step
  in. Now `floor <= 0` and `total < 0` are both unreadable.
* **The floor counted entries, not distinct flags.** Eighteen copies of one flag cleared an
  eighteen-flag floor, and so did eighteen entries with no `key` at all — both verified to
  exit 0 *and* print "Every flag is off; the demo is at its quiet baseline". Now
  `distinct_keys`, and keyless entries collapse onto one placeholder, which is the useful
  direction.

**Three claims the code did not support.** The `Makefile` comment said the gate "refuses to
sample for 35 minutes against a cluster with something already injected" — it does not and
never did, and `soak.py` and this entry both already said so; the same comment said all seven
signals are checked "on every tick" when the seventh is read once. `read_flag_state`'s
docstring promised the exit code and stderr were attached on *unparseable* stdout when the
code only does that on *empty* stdout. All three are fixed, and the Makefile now records what
it used to claim.

**Coverage gaps, now closed.** Nothing tested that `main` reads flag state at all — replacing
the call with a hardcoded quiet `FlagState` left all 212 tests green, which is the original
defect's own shape one level up. Nothing asserted either UNREADABLE diagnosis line. The
`isinstance(floor, bool)` guard had no test while its `total` twin did. All are now
break-verified, and `main`'s wiring most of all.

**Two tests gave up the `test_invariant_` prefix.** `..._evaluate_gate_has_no_default_flag_state`
asserts a `TypeError` from Python's own argument binding, and
`..._a_live_flag_is_readable_state_not_a_read_failure` asserts the *absence* of a condition.
Neither can be watched going red — breaking the first means *adding* a default — and
CONSTRAINTS #5 reserves that prefix for tests that have been.

**One gap left open and ticketed: SEN-18.** The floor counts distinct keys and never checks
the roster against the eighteen recorded names, so a chart bump that *renames* a flag keeps
the count and loses the ground truth. That is this entry's own failure mode one level up, and
folding a roster check in here would have needed the names moved out of `OPEN_QUESTIONS.md`
into code. `flags.py` and `chaos/README.md` now say in prose that nothing reads them.

### Demonstrated against a live cluster

2026-12-17, `k3d-sentinel`, chart 0.42.6, 29/29 pods Running. SEN-3's "done when" asks that an
injected flag make the soak refuse to certify a quiet baseline, **demonstrated**. Four runs,
3 ticks x 10s each (the shipped default is 35 x 60s; the gate predicate is the same code):

| Run | Cluster | `flag_failures` | Gate | Exit |
|---|---|---|---|---|
| A | quiet, 18 off | as shipped | **PASS** (3/3 SUCCESSFUL) | 0 |
| B | `emitRawPii` **on** | as shipped | **FAIL on 1 signal: flags** | 1 |
| C | `emitRawPii` **on** | neutralised to `return []` | **PASS** (3/3 SUCCESSFUL) | 0 |
| D | restored, 18 off | as shipped | **PASS** (3/3 SUCCESSFUL) | 0 |

A and D rule out a gate that always fails. C is the break-verification and the whole point:
only the flag term was removed, every other signal was identical and green, and the same
injected cluster was then **certified as a quiet baseline**. `chaos/soak.py` was restored
byte-identical by SHA-256 (`46e14ef8...fcf0a4`).

**`emitRawPii` was chosen because it breaks nothing.** `OPEN_QUESTIONS.md` records it as
"**Not a failure** — controls PII emission". So in run B every other signal was genuinely
healthy — `/api/products` 200 on 3/3, both restart counters flat, the oracle's own verdict
3/3 SUCCESSFUL, printed by the gate as `(oracle verdict was 3/3 SUCCESSFUL)`. Nothing except
the flag read could have caught it, which is the claim under test. A damaging flag would have
tripped other signals too and proved less. `productCatalogFailure` was avoided for the reason
`OPEN_QUESTIONS.md` already gives: its targeting maps both branches to `off`.

**D-030 was re-confirmed in passing.** With the ConfigMap patched to `on` but before
`rollout restart deploy/flagd`, OFREP still served all 18 as `off`. The edit alone does not
propagate — measured again, 2026-12-17, not inherited.

**What the demonstration used that the documented procedure does not.** `chaos/README.md`
says `kubectl edit configmap flagd-config`, which needs a terminal editor. This used a JSON
**merge** patch touching only `.data["demo.flagd.json"]`, which is also what keeps Helm's
`app.kubernetes.io/managed-by` and `meta.helm.sh/release-name` on the object — confirmed
present afterwards. `kubectl create configmap --dry-run` would have dropped them. The cluster
was left byte-identical to how it was found, verified by SHA-256 of the ConfigMap value
(`20a4c5d5...eb5061`); a first restore attempt matched semantically but lost the file's
trailing newline, and was redone with the pristine bytes rather than called identical.

**Still not demonstrated:** a *mid-soak* flip, which the next section explains is out of
scope, and a full 35 x 60s run against an injected cluster, which exercises no code path the
3-tick runs did not.

### What this does NOT certify, stated rather than implied

**Flag state is read once, at tick 0.** So the gate certifies "nothing was injected at the
start", not "nothing was injected during". A mid-soak flip is not directly watched. It is not
wide open either: D-030 requires a flagd **restart** to propagate a flip, and the restart
signals gate on exactly that. Per-tick reads would each stand up a port-forward, and the
injector that would flip anything is not written yet.

**The soak does not abort on bad flag state.** It warns at tick 0 and samples anyway. Stopping
there would report one failing signal and hide the rest, against this file's own rule that
every reason is printed. The operator gets the warning at second three instead of minute
thirty-five and can Ctrl-C.

**A live flag still exits 0 from `make flags`.** That exit code answers "could flag state be
read?", not "is the baseline quiet?" — during an injection a live flag is the *correct* state
and the diagnostic must not start failing then. The quiet-baseline judgement is the soak's,
where it is a gate. Pinned by
`test_a_live_flag_is_readable_state_not_a_read_failure`, because without a test that
distinction is a comment and the next reader tightens it.

**The floor is pinned, not read from the cluster.** 18, from chart 0.42.6, verified in
BUILD_LOG 2026-11-23 and recorded in `OPEN_QUESTIONS.md`. Reading it live from the same place
that went wrong would agree with itself. SEN-2 owns the live read.

### A stale fixture this exposed

`test_all_flags_off_is_the_quiet_baseline_and_exits_zero` used **two** flags as its quiet
baseline and went red on the first full run. The test was not wrong before — fixture size did
not matter when only emptiness was checked — but it read as "two flags, both off, therefore
quiet", which is the exact inference this entry exists to stop. It now passes
`expected_floor=2` explicitly, and a new test asserts the same two flags are **not** a
baseline against the real floor, so the explicit floor cannot be mistaken for a workaround.

---

## D-033 — CI builds the image it was created to defend, and never cancels a `main` run

**Decided by:** Claude Opus 5 (Claude Code), closing SEN-14
**Date:** 2026-12-12
**Verified by:** **VERIFIED BY RUNNING.** CI run `48954457962` on PR #6: all three jobs
green — and read from the log, not from the tick. `Success: no issues found in 14 source
files` from *inside* the image, `runtime image carries neither tests/ nor chaos/`, `156
passed`, `postgres:16.16-alpine` pulled, `OK primary groq/openai/gpt-oss-120b`.
Locally beforehand: `actionlint` v1.7.12 against the rewritten workflow → **zero findings**
(it parses the file, so that is the YAML check too), and the dev image built with
`mypy --strict` passing inside it. Three of the new gates were then **break-verified**
(table below); the other three changes have nothing to break.
**Status:** active

An external audit of `.github/workflows/ci.yml` produced twelve items. Four were real,
mechanical and are fixed here. The rest are recorded below, because *what an audit got
wrong* is worth as much as what it got right when the next one arrives.

### What was wrong, and is now fixed

**1. A `main` run could be cancelled before it verified anything.** `cancel-in-progress:
true` with `group: ci-${{ github.ref }}` kills a superseded run. On a PR branch that is
free; on `main` it means two commits landing close together leave the first one verified by
nothing. Not theoretical — CLAUDE.md rule 8 permits doc-only nits straight to `main`, which
is exactly when commits cluster. Now `${{ github.ref != 'refs/heads/main' }}`.

**2. CI never built the Docker image.** This is the one that matters. The incident that
*created* this workflow (2026-11-24, `ci.yml:3-8`) was `chaos/` missing from the dev image:
`make typecheck-docker` died with "Cannot read file 'chaos'" and a session reported that
gate green. CI was the response — and CI then never built the image, so the exact failure
class it exists to catch stayed invisible to it. The only thing protecting `Dockerfile:51`
was the comment above it.

It compounds, because `make check-docker` is the **only working local gate** on the dev
host (Windows Application Control blocks `tiktoken` and the `mypy` binary natively). A
Dockerfile regression therefore breaks the developer's only gate and no other check in the
repo notices.

The new `image` job builds the dev target, runs `mypy --strict src chaos` inside it, builds
the runtime target, and asserts the runtime image carries neither `tests/` nor `chaos/` —
which `Dockerfile:50` claims ("DEV STAGE ONLY: operational tooling must not ship in
runtime") and nothing enforced. It deliberately does **not** use `docker compose build`:
compose mounts `./src`, `./tests` and `./chaos` over the image, which would hide precisely
the missing-`COPY` bug the job is here to catch.

**3. `postgres:16-alpine` floated, in two files.** Pinned to `16.16-alpine` in
`ci.yml` *and* `docker-compose.yml`. Both, because `ci.yml:47` keeps the two on one image on
purpose, so pinning one alone would reintroduce the drift that comment exists to prevent.

**4. `actions/checkout` left a credential on disk.** Default `persist-credentials: true`
writes a token into `.git/config` for the rest of the job while third-party code runs.
`permissions: contents: read` already capped the damage; nothing needed the token after
checkout. Now `false` on every checkout.

Plus `actionlint`, pinned, as a step in `gates` rather than a job of its own — so it
inherits whatever branch protection eventually requires, instead of adding one more check
nobody must pass. It was run against the workflow *before* being added and found nothing,
which is the only reason it can be a red-capable gate on day one rather than an advisory
one.

### Break-verification

A gate that has only ever been green is not known to be a gate. CONSTRAINTS rule 5.

| Gate | Break applied | Result |
|---|---|---|
| `mypy --strict` inside the dev image | commented out `COPY chaos ./chaos` and rebuilt | **RED** — `mypy: error: Cannot read file 'chaos': No such file or directory`, exit 2. The 2026-11-24 failure, reproduced verbatim. |
| runtime image carries no `tests/`, no `chaos/` | ran the check against `sentinel-dev:ci`, which does carry both | **RED** — `::error ... /app/tests ships in the runtime image`, exit 1 |
| `actionlint` | `runs-on: ubuntu-lates` | **RED** — `label "ubuntu-lates" is unknown`, exit 1 |

`Dockerfile` and `ci.yml` were restored and confirmed byte-identical by SHA-256 after each.

The remaining three changes cannot be break-verified and are not claimed to be:
`cancel-in-progress` is a condition whose effect only appears when two commits race on
`main`; a pinned image tag and `persist-credentials: false` have no condition to invert.

Two of the three break tests failed on the first attempt because of bugs in **my harness**,
not the gates: Git Bash rewrote `/app/tests` into a Windows path so the check silently never
fired, and `$?` after a pipe read `head`'s exit status instead of the tool's. Both would have
produced a confident false "verified". Recorded because it is the third time in this repo
that the measuring instrument was the broken part — see SEN-11.

### What the audit got wrong

It claimed the non-strict preflight "exits 0 when the primary cloud model fails, printing
FAIL into unread logs while showing a green checkmark". **That is false** — `_main` sets
`worst = 1` on a FAIL regardless of `strict`, and a denied model turns the job red.
Verified by running it, both ways, in SEN-13.

It is worth recording *why* it was wrong, because an earlier version of SEN-13 made the
identical claim: both were inferred from reading `preflight.py` and `ci.yml` instead of
executing them. Two independent readers, the same plausible wrong answer, one command to
settle it. That is D-005 and D-006 restated, and it is the argument for CONSTRAINTS rule 1
in its strongest form. The audit's *prescription* (require the primary) is right anyway,
for a reason it did not identify: a **rotated** key, not a dead model, is what silently
turns the check green — SEN-13.

Two more items were already done: it proposed stub-based fallback-routing tests, which are
`tests/test_invariant_fallback_is_visible.py`, and it proposed SAST, which is already on
(`ruff`'s `select` includes `S`, flake8-bandit, with `S101` ignored in `tests/`).

### What was declined, deliberately

- **SHA-pinning the actions.** `actions/checkout@v7.0.1` is an exact version tag, not a
  floating major, and `ci.yml:33-35` already weighed this and rejected `@v7`. A digest is
  strictly stronger, since a publisher can move a tag. Not an oversight; not free either.
- **Typing `tests/`.** Real decision, not a cleanup. SEN-4 owns the claim.
- **The duplicate `uv sync`.** ~20s with `enable-cache: true`.

### What was split out rather than done here

`pip-audit` was in scope until it was run. The locked dependency set — `--no-dev`, so
everything that **ships** — has **65 known vulnerabilities across 7 packages**, including a
`certifi` bundle that trusts a root whose intermediates have compromised private keys, and
a LiteLLM privilege-escalation advisory. Adding the scanner here would mean either a red
build on arrival or an ignore list of 65 CVE ids, and a scanner told to ignore everything it
found is worse than no scanner because it looks like coverage. SEN-15 upgrades the
dependencies and adds `pip-audit` as a failing gate in the same PR, so its first run is
against a clean baseline.

### What still is not true

**None of this is binding.** `main` has no branch protection (`gh api
.../branches/main/protection` → 404, *"Branch not protected"*) and every check reports
`isRequired: false`. A more thorough `image` job that cannot block a merge is still only a
signal a human has to notice. That is the highest-value item in the whole audit, it is
human-only, and it is tracked in SEN-13 §2.

Also filed, not fixed: SEN-16 (no job anywhere runs the cluster gates, and `ci.yml`'s
pointer to the nightly question named a ticket that is now closed), SEN-17 (`pytest` runs
with `SENTINEL_TRACES_ENABLED=false`, so the OTLP path that the fallback is supposed to be
visible on is never exercised in CI — which the audit missed entirely).

---

## D-032 — All six watched signals gate, and an unreadable one fails

**Decided by:** Claude Opus 5 (Claude Code), closing SEN-1
**Date:** 2026-12-11
**Verified by:** **VERIFIED BY RUNNING.** `ruff check` and `ruff format --check` clean,
`mypy --strict src chaos` → *Success: no issues found in 14 source files*, full suite in the
container → **181 passed** (up from 156).

**Corrected before merge, after the rule-11 explainer pass.** It confirmed by running that a
falling restart counter was reported as having *climbed*, that `_cpu_m` rejected the valid
Kubernetes quantities SEN-2 will feed it, that the `headroom` kwarg was named for the
complement of what it held, and that two claims in this entry and the module docstring were
broader than the diff supported. All fixed in a second commit; the table below is the re-run.

Break-verified per CONSTRAINTS #5. **All eleven** gating conditions were neutralised in turn,
the named test watched to go red, and `chaos/soak.py` restored and confirmed byte-identical.
The first version of this table had eight rows and claimed "each" condition; the explainer
pass counted the conditions and found two uncovered -- the restart-unreadable branch and the
opensearch-unreadable branch, which are the "an unreadable reading fails" half of this
entry's own headline. Both are now covered:

| Condition neutralised | Named test that went red | Others red |
|---|---|---|
| `if not ticks:` | `test_an_empty_soak_is_not_a_pass` | 0 |
| `if off_verdict:` | `..._each_signal_fails_the_gate_on_its_own[verdict]` | 3 |
| `if bad_bind:` | `..._each_signal_fails_the_gate_on_its_own[binding]` | 2 |
| `if bad_api:` | `..._each_signal_fails_the_gate_on_its_own[api_products]` | 1 |
| `if unreadable:` (restarts) | `test_invariant_an_unreadable_restart_count_fails_the_gate` | 3 |
| `if rose:` | `test_invariant_a_restart_climb_fails_the_gate` | 1 |
| `if fell:` | `test_invariant_a_falling_restart_count_is_not_reported_as_a_climb` | 0 |
| `if unreadable_cpu:` | `test_invariant_an_unreadable_gating_signal_fails_the_gate` | 0 |
| `if at_limit:` | `..._each_signal_fails_the_gate_on_its_own[flagd_cpu]` | 2 |
| `if unreadable_mem:` | `test_invariant_an_unreadable_opensearch_reading_fails_the_gate` | 2 |
| `if hot:` | `..._each_signal_fails_the_gate_on_its_own[opensearch_rss]` | 2 |

**A caveat on how that table was produced, because it nearly went the other way.** The first
run of the break harness reported all eight conditions *unenforced*. The harness was wrong,
not the gate: it parsed pytest's `FAILED tests/...::name` with `line.split(" ")[0]`, which
yields the literal string `FAILED`, so every comparison failed. Fixed to take the path token.
Had the bug gone the other way -- a matcher that matched everything -- it would have produced
eight confident rows having verified nothing, which is precisely the defect D-031's corrected
table was about. A break harness needs its own contrast case: the eight "others red" counts
above are that, since a matcher returning a constant cannot produce 4, 3, 2, 3, 3, 2, 2, 1.

**Status:** active — governs what `make soak` certifies

### The decision

`summarise`'s predicate was `all(t.verdict == "SUCCESSFUL" for t in ticks) and not bad_bind`
while the module docstring listed **six** watched signals and argued, one by one, why each
"is here rather than being assumed". Four were collected, printed, and then ignored by the
verdict. All six now gate, and a reading that cannot be read fails the signal it belongs to.

The judging is split out of the printing: `evaluate_gate(ticks) -> GateVerdict` is pure, and
`GateVerdict.signals()` names every failing signal rather than only the first. That split is
what makes the break-verification above possible at all. While the gate was two conditions,
**four of the six signals had no failing state to test against** — they could not have been
break-verified even in principle, because nothing they did could change the outcome.

Restarts gate on a **change**, not an absolute count. The docstring says "an unprompted restart
*mid-trial*", which is a delta: opensearch carried five restarts from before D-029 raised its
limit, and gating on the absolute count would make the baseline permanently uncertifiable
without deleting the pod. `test_restarts_that_predate_the_soak_do_not_fail_it` pins that.

It compares **consecutive** readings rather than `min`/`max`. Both detect the same bad series,
but min/max cannot say which way the count moved, and the first implementation reported a
counter falling `5 -> 0` as *"climbed 0 -> 5"* -- an inverted fact about the operator's own
cluster, which sends the reader hunting the wrong event. A fall is still a failure: a restart
counter only resets when the pod is replaced, and a pod replaced underneath the soak is not a
quiet baseline either. Both directions are now reported as what they are, and
`test_invariant_a_falling_restart_count_is_not_reported_as_a_climb` asserts the word
"climbed" is absent from a fall.

### Two limits, stated rather than hidden

1. **opensearch RSS gates on headroom, not on the slope.** The max reading must stay under
   90% of the limit. The slope is *not* gated, because `_report_opensearch_trend` divides by
   surviving readings rather than elapsed ticks, so a sparse series reads far too steep
   (SEN-6). Gating on a number known to be wrong would be worse than not gating. SEN-6 fixes
   the arithmetic and then adds the slope here.
2. **flagd's CPU ceiling is the 500m constant from D-029, not the live limit.** Reading the
   running object needs a cluster, and this predicate is pure so it stays testable without
   one. The ceiling is a keyword argument, and
   `test_the_flagd_cpu_ceiling_is_a_parameter_not_a_hardcoded_constant` pins that it is
   injectable, so SEN-2 can supply the live value without reshaping the gate.

   `_cpu_m` now accepts decimals for the same reason. `0.5` and `1.5` are ordinary Kubernetes
   CPU quantities, and rejecting them would not have meant "ignored" -- `evaluate_gate` turns
   an unreadable CPU reading into a gate FAILURE, so the moment SEN-2 fed a live `cpu: 0.5`
   limit through here, a perfectly readable limit would have failed the gate as unreadable.
   The opensearch threshold kwarg was also renamed from `headroom` to `max_fraction_of_limit`:
   it holds the fraction *allowed* (0.9), the complement of the headroom (0.1), and a caller
   reading `headroom=0.9` as "require 90% headroom" would have passed 0.1 and inverted the
   gate into one that fails every healthy reading.

`node_cpu` and `flagd_mem` deliberately do **not** gate — they are host context, not rig
health — and `test_node_cpu_and_flagd_mem_are_reported_but_do_not_gate` pins that exception
so it stays a choice rather than an oversight. One correction there: an earlier draft of the
module docstring said both are "reported". `flagd_mem` is **not** — `grep` finds it only in
the dataclass and its two assignments, so it reaches a human solely through `--out` JSON. It
is *recorded*, not reported, and the docstring now says so. SEN-7 decides whether to print it
or drop it.

### What this supersedes

The tripwire from D-031, `test_gate_currently_ignores_four_of_its_six_signals_see_gla15`,
carried an instruction to invert it in the commit that closed this gap. It is inverted here,
on the same fixture, as
`test_invariant_the_gate_certifies_all_six_signals_it_claims_to_watch`. The module docstring's
`NOTE (GLA-15)` paragraph is replaced by a statement of what is enforced.

## D-031 — An unreadable reading is never a number, and never "quiet"

**Decided by:** Claude Opus 5 (Claude Code), closing GLA-18
**Date:** 2026-12-11
**Verified by:** **VERIFIED BY RUNNING.** `ruff check`, `ruff format --check`,
`mypy --strict src chaos` (*Success: no issues found in 14 source files*) and the full
suite in the container: **156 passed**. The pre-change total of 86 is *derived by
subtraction*, not observed in this session.

**Corrected before merge, after the rule-11 explainer pass**, which read the diff against
this entry and found two rows of the table below claiming more than the diff supported.
Both are fixed in place rather than superseded: this entry had never reached `main`, and
shipping a verification table I could not stand behind -- in the very entry whose subject
is reassuring output -- would have been the exact failure CONSTRAINTS #5 exists to catch.
The correction is recorded here, in the commit message, and in the PR body.

Break-verified in two independent rounds, per CONSTRAINTS #5 — each original defect was
put back and the named test watched to go red, then restored. The last row is marked
separately because it is **not** a restored defect; see below the table.

| Round | Defect restored | Named test that went red |
|---|---|---|
| A | `payload.get("flags", [])` | `test_read_flags_raises_when_the_flags_key_is_absent` |
| A | the unconditional quiet-baseline message | `test_invariant_zero_flags_is_not_the_quiet_baseline` |
| A | `return EXIT_OK` always | `test_invariant_zero_flags_does_not_exit_zero` |
| A | `f"{flag.get('key'):36}"` -> `format(None, '36')` | `test_render_does_not_raise_on_a_keyless_flag` |
| B | `rows[0]` without a count check | `test_invariant_two_matching_pods_is_ambiguous_not_the_first_one` |
| B | `re.fullmatch(r"(\d+)Mi", ...)` | `test_mi_used_to_drop_gibibytes_silently` |
| B | early `return` under the trend threshold | `test_invariant_an_entirely_unreadable_soak_says_so_loudly` |
| B | *(not a defect -- see below)* `and not bad_bind` removed | `test_invariant_gate_fails_if_the_lb_ever_left_loopback` |

Round A broke only `flags.py` and Round B only `soak.py`; in Round B every `test_flags.py`
test stayed green, which is what makes each break attributable to its own test rather than
to collateral damage. Twelve further tests also went red in B and six in A — they catch
the same defects from other angles, which is wanted, not noise.

Two corrections to that table, both found by the explainer pass:

- **Row A4 originally read `flag["key"]` unguarded, naming
  `test_flag_key_survives_a_missing_key`.** No such expression existed on `main`; the real
  defect was the report's format spec, where `flag.get("key")` returns `None` and
  `format(None, '36')` raises. The row break-verified a *synthesized* defect while the
  sentence above the table claimed each original one was put back. Re-run with the genuine
  defect restored: `TypeError: unsupported format string passed to NoneType.__format__` at
  `chaos/flags.py:179`, and the test that went red was
  `test_render_does_not_raise_on_a_keyless_flag`. Restored and confirmed byte-identical.
- **Row B4 is not a restored defect.** `and not bad_bind` was already present on `main`
  and `summarise`'s predicate is untouched by this change. Break-verifying a new test
  against pre-existing correct code is worth doing -- it proves the test depends on the
  code it names -- but listing it as a defect put back inflated the table from six genuine
  rows to eight.

**Status:** active — governs every reader in `chaos/`

### The decision

Three rules, now enforced by tests rather than by prose:

1. **A reading that cannot be trusted returns a marker, never a plausible number.**
   `chaos/soak.py` returns `?` (nothing came back) or `?multi` (several rows matched).
   One exception, not fixed here: `namespace_restarts` is typed `int` and signals failure
   as `-1`. Negative, so not plausible, but a number and not a marker. GLA-22.
2. **An unreadable flag state is never reported as the quiet baseline, and never exits 0.**
   `chaos/flags.py` separates *every flag off* (scoreable) from *zero flags* and *no
   `flags` key* (both unscoreable).
3. **Readings that cannot be parsed are counted out loud**, never dropped silently.
   This applies to the node-cpu line as well as the opensearch trend. Making a reading
   *unreadable* is only half the job: `?multi` does not match the node-cpu regex, so a
   filter-only summary would have made that line VANISH where it previously printed a
   wrong-but-present number -- one silent failure traded for another. The explainer pass
   caught that; the summary now names the unreadable values and shouts when none parse.

### Why

Each rule replaces a defect whose failure mode was a *reassuring* output, which is the
only kind that survives review.

`payload.get("flags", [])` turned "flagd told us nothing" into "nothing is set", and the
report then printed *"Every flag is off; the demo is at its quiet baseline"* — on the one
tool that establishes whether a fault is injected — and exited 0. A scored run started
from that reading would be measuring something nobody could name afterwards.

`splitlines()[0]` attributed a reading to whichever pod `kubectl` happened to list first.
BUILD_LOG 2026-11-24 records the identical bug one file over, where `.items[0]` during a
rollout read whichever pod sorted first. The same defect was present in `node_cpu`, where
`k3d --agents 1` would have triggered it; both now share `_single_row`.

Scope of that risk, corrected after the explainer pass: an earlier draft of this entry
said two flagd pods was "the normal state during the measurement". It is not, for this
script. `soak.py` IS the quiet baseline, so nothing is injected while it runs and flagd is
not expected to be mid-rollout. Two matching pods is the normal state during *injection*
(D-030 restarts flagd to flip a flag) and the injector is unwritten. Here the marker guards
against an out-of-band restart, a chart bump, a node count above one -- and against the
future injector, which will read these same helpers. The fix is right; the justification
was borrowed from a caller that does not exist yet.

`_mi` matched `^\d+Mi$` and nothing else, so a single `1Gi` reading left the trend without
a word — and `_report_opensearch_trend` printed *nothing at all* when fewer than four
readings parsed. An entire soak in which the `app.kubernetes.io/name=opensearch` selector
had stopped matching was therefore indistinguishable from a perfectly flat one, for the
component that OOMKilled five times.

### What this does not do

It does not widen the gate. `summarise` still certifies only `verdict` and `binding` — two
of the six signals its docstring names. That gap is GLA-15 and is now pinned by
`test_gate_currently_ignores_four_of_its_six_signals_see_gla15`, which asserts today's
behaviour deliberately and carries an instruction to invert it in the commit that closes
GLA-15. A known gap with a tripwire on it beats a known gap in a docstring.

That tripwire's fixture was also corrected after the explainer pass. It used `flagd_cpu`
`499m`, which is *under* the 500m limit D-029 sets, left `opensearch_mem` healthy, and had
a single tick -- so of the four signals it claimed to be alarming on, two were not, and a
restart gate implemented as a mid-trial *delta* would have stayed green against one tick
and never tripped it. Now `750m`, `2040Mi`, and two ticks with a 0 -> 3 restart delta.

Three more gaps found by SEN-1's explainer pass are ticketed rather than fixed: **SEN-10**
(`namespace_restarts` sums across the namespace before differencing, so an offsetting pair --
one pod restarting while another is replaced -- cancels and the gate stays green; and its
`isdigit()` filter silently drops a container that is not yet reporting, which this change
promoted from a printed number into a gating input), **SEN-11** (break-verification is
hand-rolled and thrown away every time, so the strongest claim in this repo is a markdown
table nobody can re-run) and **SEN-12** (the verdict-to-exit-code hop, the only part CI
actually observes, has no test).

Two further gaps found by the earlier explainer pass are ticketed rather than fixed: GLA-21 (the
trend's `Mi/tick` divides by surviving readings, not elapsed ticks, so a sparse series can
read far too steep) and GLA-22 (`lb_binding`, `namespace_restarts`, `opensearch_restarts`
and `_http_status` have no tests at all -- `lb_binding` most notably, since the gate that
consumes it is tested while the reader that produces it is not).

## D-030 — The injector flips flags through the ConfigMap, and flagd-ui is removed
**Decided by:** Claude Opus 5 (Claude Code), on the user's instruction to inspect, fix,
test and re-evaluate
**Date:** 2026-11-24
**Verified by:** **VERIFIED BY RUNNING**, as a three-stage experiment against the live
cluster (`adFailure`, chosen because it evaluates `STATIC` with no targeting rules):
(1) baseline `off` in both the ConfigMap and flagd's OFREP answer; (2) ConfigMap patched
to `on` and read back to confirm the write landed — flagd still served `off` **75 seconds
later**; (3) `rollout restart deploy/flagd` — the new pod's `init-config` log showed it
had copied `'on'`, and OFREP then served `on`. Reverted to `off` and re-verified at both
levels. Also verified that `kubectl exec` is **not** an option: both containers are
distroless, with no `/bin/sh` and no `ls` on `PATH`.
**Status:** active — decides the injector's mechanism; the injector itself is unwritten

### The decision

The fault injector flips a flag by editing `configmap/flagd-config` and then restarting
the flagd deployment. `flagd-ui` is not installed (`chaos/values-m1.yaml`).

### Why the obvious options are closed

flagd reads `file:./etc/flagd/demo.flagd.json`, and that path is an **emptyDir**, not the
ConfigMap. An `init-config` initContainer copies the ConfigMap into it at pod start. So:

| Candidate path | Verdict |
|---|---|
| Edit the ConfigMap alone | **Does not work.** The file flagd reads is a copy made at pod start. Verified: no propagation after 75s, and it never will. |
| `kubectl exec` and write the file | **Impossible.** Both containers are distroless. |
| flagd-ui's web app | Works, but see below. |
| ConfigMap + `rollout restart` | **Works.** Verified at two independent levels. |

### Why flagd-ui is removed rather than kept

Two independent reasons, either sufficient:

1. **It is an unauthenticated writer to our fault ground truth.** The write goes to a
   shared emptyDir, not the API server, so there is no Role or RoleBinding in the
   namespace — none is needed. Anyone who can reach the port can flip the flags that *are*
   the injected fault, and **the apiserver audit log will never show it**. That audit
   policy is a planned M1 artifact; it would have been blind to the one mutation that
   matters most.
2. **Its `SECRET_KEY_BASE` is hardcoded in the public chart.** Phoenix signs session and
   LiveView tokens with it, so the signing key of every default install of this chart is
   public. Rotating it would mean restating the whole sidecar block in our values and
   pinning chart internals; removing a component we do not need is cheaper and total.

Nothing depends on it: flag *evaluation* is flagd's own job on 8013/8016. Flag state is
still readable — `make flags` (`chaos/flags.py`) asks flagd over OFREP and cannot write.

### The cost, stated plainly

**The injector's own mechanism perturbs the system under test.** A flagd restart is
exactly the event that triggers the HTTP/2 `SETTINGS`-frame pathology recorded in
BUILD_LOG 2026-11-23, and every flag-evaluating service blips while flagd is down. So
every injection begins with a disturbance that is not the fault being measured.

This is a measurement-validity problem, not a tidiness problem, and it is **not solved
here**. One mitigation is already in place and one is required:

- *In place:* flagd now has a CPU limit (D-029), so the pathology cannot become node
  pressure, and node pressure is what kills the oracle's canary.
- *Required before any scored run:* the oracle must not open its window until flagd is
  `Ready` **and** an OFREP read confirms the new variant. Logged in `OPEN_QUESTIONS.md`.

The alternative worth costing later is pointing flagd's `--uri` at the read-only ConfigMap
mount so kubelet's own sync propagates the change with no restart. Untested — flagd's file
watcher versus kubelet's symlink swap is exactly the kind of thing to verify rather than
assume.

---

## D-029 — The demo's install is a contract, not chart defaults
**Decided by:** Claude Opus 5 (Claude Code), on the user's instruction to inspect, fix,
test and re-evaluate
**Date:** 2026-11-24
**Verified by:** **VERIFIED BY RUNNING.** Overrides checked three ways: `helm template`
diffed against a default render before touching the cluster (load-generator Deployment and
Service gone; flagd rendered with one container and no `SECRET_KEY_BASE`; `cpu: 500m`;
opensearch `2Gi`); then applied to the live cluster through the patched `up.ps1` and
re-read from the running objects; then the routes re-probed — `/` 200, `/api/products` 200,
canary 200, `/feature/` **503**. `frontend-proxy` stayed healthy without either removed
upstream. `ruff`, `ruff format` and `mypy --strict` clean over `src tests chaos`; 33 tests
pass.
**Status:** active

### The decision

`chaos/up.ps1` installs the OpenTelemetry demo with `--values chaos/values-m1.yaml`, and a
missing values file is **fatal**. Four chart defaults are overridden, each naming the
default it replaces so a chart bump fails loudly instead of silently reverting.

### Why

`up.ps1` passed **no values at all**, so every default applied. That is how the load
generator came up ON while `docs/PLAN.md` M1 requires it off: not a bug anyone wrote, but
the absence of a decision. A default that is fine for a demo is not automatically fine for
a ruler, and the rig had never written down which defaults it was accepting.

| Override | Chart default | Why it is wrong for a ruler |
|---|---|---|
| `load-generator.enabled: false` | `true`, 5 Locust users | Background load is an uncontrolled second variable in every trial, and it puts the probe in contention with it |
| `flagd.resources.limits.cpu: 500m` | **no cpu limit at all** | Unbounded, flagd's restart pathology took ~3 cores and 62% of the node. Node pressure kills the oracle's canary, which makes the verdict `INCONCLUSIVE` in *both* arms and silently loses the trial |
| `flagd.sidecarContainers: []` | a flagd-ui sidecar | See D-030 |
| `opensearch.resources.limits.memory: 2Gi` | `1100Mi` | Was actively OOMKilling (5 restarts, the most recent the same day). A ruler may not have its own weather: an unprompted restart mid-trial is indistinguishable, on the no-op arm, from the injected fault doing something |

The opensearch heap stays at `-Xms400m -Xmx400m` deliberately. This raises the ceiling the
JVM is killed against; it does not hand OpenSearch more heap to fill.

---

## D-028 — The oracle's route: control plane out of the path, canary in it
**Decided by:** Claude Opus 5 (Claude Code), implementing the option recommended in
`OPEN_QUESTIONS.md`, on the user's instruction to continue development
**Date:** 2026-11-23
**Verified by:** **VERIFIED BY RUNNING.** All three verdicts forced against the live
cluster, twice (once before the review fixes and once after): healthy `SUCCESSFUL`;
`frontend-proxy` scaled to 0 gives canary 3/3 + store 0/3 `FAILED` with `HTTP 503`; a dead
port gives `INCONCLUSIVE`. `frontend-proxy` restored and re-verified both times. 33 unit
tests pass, the named invariant was **break-verified** (canary-first precedence disabled,
`test_invariant_blind_probe_never_returns_failed` failed, restored, green). `ruff` and
`mypy --strict` clean over `src tests chaos`.
**Status:** active — resolves two `OPEN_QUESTIONS.md` items raised 2026-11-23; the oracle
itself is still unwritten

### The decision

`OPEN_QUESTIONS.md` offered three routes and recommended the first. Taken as recommended:
a k3d loadbalancer host port plus a Traefik `Ingress`, so the path is

```
host:18080 -> k3d serverlb -> traefik -> frontend-proxy -> the demo
```

Rejected: a `NodePort` on `frontend-proxy`, because it edits a chart-owned Service and
would have to be re-applied on every chart bump, fighting the 0.42.6 pin. Also rejected:
a reserved tainted agent node, which is closest to the plan's literal wording but costs a
node's worth of RAM on a laptop and leaves the probe resolving through cluster DNS anyway.

### The residual dependency, stated because `OPEN_QUESTIONS.md` asked the ADR to state it

This removes the **control plane** from the probe's path. It does **not** achieve
isolation, and the plan may not claim it does:

- Traefik is an in-cluster pod.
- The k3d serverlb is a container on the same Docker network.
- The probe process shares the host kernel with the entire cluster.
- The canary is scheduled by the same scheduler onto the same single node.

So the honest claim is narrower than "the probe is outside the failure domain". It is:
**the probe's remaining shared failure modes now surface as explicit `INCONCLUSIVE`
results instead of silent false `FAILED` ones.** That is weaker, checkable, and it is what
D-026 and §11.4 actually require. Converting blindness into an admission is the whole
contribution; it does not deliver a measurement under a node-level fault.

### The canary, and why precedence is not stylistic

A self-check target (`traefik/whoami:v1.10.4`, namespace `sentinel-probe`, path
`/__sentinel_canary__`) exists because on the no-op arm *"the service is broken"* and
*"my probe path is broken"* are the same observation from outside the cluster. `decide`
checks the canary **first**: grading the store first would report every broken-path run as
`FAILED` — "a real fault that was not recovered" — manufacturing confident negative
readings out of blindness. Checking the canary first makes blindness strictly dominant, so
the only way to reach `FAILED` is positive evidence that the instrument worked plus
negative evidence about the subject. An honest `INCONCLUSIVE` costs one lost trial; a wrong
`FAILED` corrupts the primary metric, and on the no-op arm nothing makes it visible.

### What the mandatory explainer pass changed before this merged

Rule 11's explainer agent found real defects in the first draft. Recorded because the
review earned its place rather than rubber-stamping:

1. **The canary asserted nothing about its body**, so its identity rested entirely on
   Traefik preferring a longer path prefix. A chart bump or routing change would have let
   it answer `200` *from the demo* and vouch for a path it never tested. **That exact bug
   had already happened once** — the first "liveness check" attempt was unknowingly
   measuring the demo. It now requires `Hostname:` in the body and fails closed.
2. **The two targets were sampled in sequence**, canary to completion and then the store.
   With a 10 s timeout a hard-down store makes its window up to `samples x timeout` long,
   so it was graded against canary evidence minutes stale — resurrecting the false
   `FAILED` the canary exists to prevent, invisibly, because every verified case had been
   a steady state. Sampling is now interleaved round-robin.
3. **A bad `--base-url` returned `INCONCLUSIVE` (exit 2)**, blaming the cluster for an
   operator typo. Validated in `main` now, exit 3.
4. **One tolerance was applied to both targets**, though the costs are asymmetric: a
   tolerated canary failure buys a *more confident* `FAILED`. Split, and the canary is
   stricter by default (0 vs 1). The measured route showed zero failures in 12 samples, so
   there was no evidence for the laxer value on the instrument.
5. **The canary was `Burstable` with `replicas: 1`**, so the kubelet could evict the very
   thing that detects node pressure. Because `INCONCLUSIVE` is never recovery, a flaky
   canary turns real recoveries into non-recoveries in *every* arm — a bias, not noise.
   Now `Guaranteed` (requests == limits) behind a `PriorityClass` at 1000000.
6. **`chaos/` was outside every quality gate** — `ruff check src tests` and
   `mypy --strict src`, with `[tool.mypy] files = ["src"]`. A 250-line module was linted
   by nobody. `chaos` added to all four.
7. **No tests at all**, which is precisely how the missing route got merged twice: the
   requirement lived in prose and in no test, so nothing failed. `decide` is a pure
   function; it now has 33 tests that need no cluster and no network.

### Known-open, deliberately not fixed here

- **The live cluster's loadbalancer binds `0.0.0.0:18080`, not loopback.**
  `chaos/k3d.yaml` declares `127.0.0.1:18080:80` so a fresh `make cluster-up` is correct,
  but `k3d` has no `--port-remove`, so the running cluster keeps the wide binding until it
  is recreated. The demo Ingress is `path: /` `Prefix`, which includes `/feature/` — the
  **flagd UI**. For as long as this cluster lives, anyone on the LAN can flip the flags
  that are the injector's mechanism and the fault ground truth. That is write access to
  the experiment's independent variable. **Recreate the cluster before any scored run.**
- **Which fault classes are in scope for the primary score** has no written answer, and
  the probe path is not independent of all of them. Tracked in `OPEN_QUESTIONS.md`.
- The oracle is unwritten: no checkout transaction, no SLO thresholds, no measured
  per-class deadline, no `Inconclusive` ledger value.

## D-027 — Single-fault scoring is a real constraint, and it was never decided
**Decided by:** the user, by asking why   **Date:** 2026-11-23
**Verified by:** NOT VERIFIED — plan change only. The claim that the metric *requires*
isolation is an argument, not a measurement; the cheap experiment that would test it is
named under Consequences.
**Status:** active — adds non-goal 8 to `docs/PLAN.md` §11.2, disambiguates §9's number 8,
and supersedes a sentence in the SRE-Marathon record in `OPEN_QUESTIONS.md`

The drafting agent wrote, in the SRE-Marathon read-up, that scoring one isolated fault is
"a defensible scope limit, not a weakness, **as long as §11.2 says so**." The user asked
why it was defensible and why we score only one fault. Both halves of the answer were
wrong in instructive ways.

1. **§11.2 did not say so.** The sentence attached its own condition and the condition was
   false: the seven non-goals never mentioned fault concurrency. The claim was
   self-invalidating and shipped anyway, one commit earlier the same session.
2. **It was never a decision.** Nothing in the plan states that faults are injected in
   isolation. It falls out of the trial arithmetic — "20 recoveries × 3 arms × the
   actionable classes, at 10–20 min per trial including reset" and "reset hygiene between
   trials" only describe a world with one fault at a time. An artifact of scheduling was
   presented to the user as a considered scope boundary.
3. **Two different concurrencies were conflated to make the gap look covered.** §9's
   headline number 8, "behaviour under concurrency", and M10's "load test at twenty
   concurrent incidents", are about *incident throughput* — Temporal, the database, the
   workers. SRE-Marathon's concurrency is about *overlapping faults whose symptoms
   confound attribution*. The plan addresses the first and says nothing about the second.
   Presenting number 8 as coverage was the same move as (1): pointing at a section that
   did not contain the claim.

### What is actually true, and is now written down

Isolation is **entailed by the primary metric**, which is a stronger defence than the one
originally offered. `attributable = recovery(agent) − recovery(no-op)` requires "recovered"
to be a binary fact about one fault that both arms faced. Under overlap, user-facing
traffic is degraded by a mixture that cannot be bisected per fault, so the quantity stops
existing — it does not merely get noisier.

**SRE-Marathon is the evidence, not the counterexample.** Its design is concurrent by
construction (~60 faults per run, ~6 active, peak 10–11), and it therefore reports
`D = ∫ min{1, e(t)+ℓ(t)} · q(t) dt` and `Degrad.Level = D_agent / D_no-action` — a
continuous integral — rather than a recovery rate, with **no confidence intervals at all**,
three runs, and a disclosed seed spread of 7.3–20.1 on a 100-point scale. Each design's
metric forces its fault regime: binary recovery with Wilson intervals buys isolation;
concurrency buys an integral and costs the intervals. That trade is the honest framing and
it belongs in the M10 ADR.

### Consequences

- **`docs/PLAN.md` §11.2 gains non-goal 8**, stating single-active-fault scoring, the reason,
  and that lifting it requires a different primary metric. The control-arms section repeats
  it where `recovery(·)` is defined, because that is where a reader would otherwise assume
  generality.
- **§9's number 8 is relabelled** "of incidents, not of faults" so the two concurrencies are
  not confused again.
- **The README may not imply the agent was tested under a pager storm**, and the M10 write-up
  states the fault regime next to every rate. An uncaveated recovery rate reads as a claim
  about operations, which is the CONSTRAINTS #1 failure mode in a new costume.
- **Cheap experiment that would test the argument, not just assert it:** inject two
  non-interacting faults on disjoint service paths in the same trial and see whether the
  oracle can still attribute recovery to each. If it can, non-goal 8 is narrower than
  written — the real boundary is *interacting* faults, not plural ones. Worth an hour at M8,
  not before the single-fault ruler works.
- **Behaviour the drafting agent should not repeat:** citing a section as support without
  reading it, and presenting a default that fell out of scheduling as a decision. Both were
  caught by the user asking "why", not by any check in this repo.

## D-026 — Argo Rollouts supplies the probe's vocabulary, not the oracle
**Decided by:** Claude Opus 5 (Claude Code), resolving the question D-025 raised
**Date:** 2026-11-22
**Verified by:** **SOURCE-VERIFIED, NOT RUN.** Read from `argoproj/argo-rollouts` at
`master`: `analysis/controller.go`, `metricproviders/` and `metricproviders/job/job.go`.
The documentation was checked first and does not answer the question either way, so this
follows CONSTRAINTS #2 and reads the implementation. **Nothing was installed and no
`AnalysisRun` was ever applied to a cluster.** Treat the standalone-reconcile claim as
read-from-source until M1 applies one.
**Status:** active — resolves the `OPEN_QUESTIONS.md` item "should the oracle and rollback
trigger be Argo Rollouts `AnalysisTemplate` rather than hand-rolled?". The answer is **no
to both**, and the reason is more useful than the answer.

D-025 said reusing Argo Rollouts would be cheaper than writing the oracle and would
strengthen the claim, because the novelty is the LLM proposal entering the gate rather
than the gate itself. That was the right question. The spike says don't.

### What the docs do not say, and the source does

The documentation describes an `AnalysisRun` only as something a `Rollout` or an
`Experiment` creates, which made the design look impossible. The source says otherwise.
`analysis/controller.go` watches `AnalysisRun` objects directly and its `syncHandler`
resolves one by namespace/name and calls `reconcileAnalysisRun(run)` with **no owner
reference check of any kind**. A bare `AnalysisRun` applied to the cluster is reconciled
and its `.status.phase` is persisted. A standalone, Rollout-free probe is therefore
supported in fact and undocumented.

Providers are a closed set in the controller (`cloudwatch datadog graphite influxdb job
kayenta mocks newrelic plugin prometheus skywalking wavefront webmetric`); new ones must
be plugins. Three of those would have fit: `prometheus`, `webmetric` (URL plus a
`jsonPath` assertion) and `job`, which runs an arbitrary Kubernetes Job and maps
`batchv1.JobComplete` to `Successful` and `JobFailed` to `Failed` — i.e. the container's
exit code, inside `backoffLimit`.

So the thing D-025 hoped for does exist. It still must not be the oracle.

### Why not the oracle — it sits in the failure domain D-023 removed it from

D-023's amendment moved the SLO probe **outside the cluster** precisely so that the
instrument does not fail together with the thing it measures. The `AnalysisRun`
controller is a Deployment in the cluster, and `webmetric` and `job` both run from inside
it: the Job provider schedules a pod on the same nodes, through the same scheduler, on the
same network. An apiserver, CNI, scheduler or node-pressure fault takes out the measurement
and the subject at once, and the arm that most needs a trustworthy reading — the no-op arm,
where nobody is intervening — is the arm whose reading goes missing.

It also degrades *open*, which §11.4 forbids: a probe that cannot run returns no
measurement, and the plan requires that an unreachable oracle mean "not recovered", never
"unknown, call it fine".

### Why not the rollback trigger — the abort is a property of the Rollout, not the run

The automatic revert is the one feature worth importing, and it is the one that does not
transfer. On a `Failed` verdict the `Rollout` controller aborts and returns the canary
weight to zero; the `AnalysisRun` reconcile path itself takes **no action at all** — it
writes a phase and stops. To get the revert, every remediation would have to be modelled
as a `Rollout` with a traffic split, which is wrong for two of the three write verbs:
`SetFlag` edits a ConfigMap that no Rollout owns, and `ScaleDeployment` changes no pod
template. Only `RollbackDeployment` even resembles a progressive-delivery step.

### What is taken instead

Not the code — the vocabulary and two pieces of discipline, which the plan had not written
down:

1. **Three-valued verdicts, not a boolean.** `Successful` / `Failed` / `Inconclusive`,
   where **`Inconclusive` pauses and asks a human** rather than guessing. Sentinel's oracle
   had two outcomes; a missing or unparseable measurement was undefined. It is now
   `Inconclusive`, and §11.4's degrade-closed rule applies to it: inconclusive is not
   recovered.
2. **A verdict is several measurements, not one sample.** Argo's `failureLimit` and
   `consecutiveErrorLimit` separate "one scrape failed" from "the service is broken".
   M1's measured recovery deadline must therefore specify a sample count and an allowed
   failure count, not just a duration.
3. **The provider/measurement seam.** Keeping the thing that takes a measurement separate
   from the thing that judges it is why Argo can swap Prometheus for an HTTP probe. The
   oracle should have the same seam so the checkout probe and a Prometheus corroboration
   are two providers behind one verdict.

### What it does to the novelty claim

It sharpens D-025's surviving claim 1 rather than weakening it. Argo Rollouts proves both
halves exist in production — an LLM-free probe that decides, and a gate that reverts on its
verdict — and proves they are **welded to a canary deployment**. The verdict cannot gate
anything but a traffic shift, and the probe cannot be asked about an operator's action. The
unoccupied space is exactly the join: an independent probe's verdict gating the revert of a
*remediation a model proposed and a human approved*. Cite Argo as the mature precedent for
the mechanism and the evidence that nobody has pointed it at an agent.

### Consequences

- **M1 writes its own probe, outside the cluster, in the three-valued vocabulary.** Do not
  add Argo Rollouts to the cluster, and do not model remediations as `Rollout` resources.
- The recovery deadline of D-023 gains a sample count and a tolerated-failure count.
- `Inconclusive` is a first-class oracle outcome and needs a ledger value and a test.
- Optional, and not for the primary score: a standalone `AnalysisRun` would make a decent
  *corroborating in-cluster* signal, free, for the fault classes where the apiserver is
  healthy. Worth it only if the outside probe is already landed and trusted.
- Still unrun: nobody has applied a bare `AnalysisRun` to a cluster here. If the
  corroborating signal is ever built, that is the first thing to verify.

## D-025 — The novelty claim was wrong. Here is what survives.
**Decided by:** Claude Opus 5 (Claude Code), on the user's instruction to scan for similar
projects   **Date:** 2026-11-20
**Verified by:** **PARTLY VERIFIED BY DIRECT FETCH.** Three papers were fetched and quoted
in this session — SRE-Marathon, TriFleetRCA, MicroRemed — and those claims are marked
**[read]**. Everything else comes from research agents reporting quotes and repo paths they
say they read, marked **[agent]**: leads, not citations, until opened. Nothing was run.
**Status:** active — supersedes the *Prior art* paragraph of `docs/PLAN.md` §1 and kills
the "read neither before M5" rule

The plan said: *"Neither centres verified recovery attributable to the agent, which is the
reason this plan exists."* **That sentence is false**, and it was written under a rule that
deferred reading the field until M5. The rule produced exactly the error it was warned
about. Three parallel scans — research benchmarks, open-source repos, methodology and
commercial — found the following.

### The collision — SRE-Marathon **[read]**

`arXiv:2609.33023` — "SRE-Marathon: A Continuous, Change-Driven Benchmark for Autonomous
Site Reliability Agents". Tian, Bai, He, Chong, Gao, Li, Jacobsen (U. Toronto; Gao at
HKUST). Submitted **26 Sep 2026** — two months before this entry.

- Runs on *"the 20-service OpenTelemetry Demo Astronomy Shop"* — this project's app, Helm
  chart 0.40.10 (this project pins 0.42.6). Plus Online Boutique and Train Ticket, live
  Kind cluster.
- **A no-action control arm**, same fault-schedule seed.
  `Degrad.Level = D_agent / D_no-action`, `D = ∫ min{1, e(t)+ℓ(t)} · q(t) dt`
  (e = failed-request fraction, ℓ = fraction slower than 2.5 s, q = entry-point request
  rate). Above 100% means the agent hurt users more than doing nothing.
- **A non-LLM rule-based "Runbook" baseline.**
- Deterministic verification: *"Because all metrics are derived from recorded system
  evidence rather than a model judge"*; *"Recovery is established when the fault's symptom
  check returns to and remains in a healthy state"*.
- Change-driven faults shipped through the release pipeline — this project's known-bad
  revision class. And it closes the same loophole: only interventions completed before the
  orchestrator reverts the fault count as repairs.

**Its headline result is the one to internalise:**

| Method | Marathon-Score (of 100) |
|---|---|
| Keep-agent — rule engine + **one** LLM call | **41.3** (best of ten) |
| **Runbook — no model at all** | **33.5** |
| Orbit + GPT-5.6 Luna — best *pure* LLM agent | 25.9 |
| ReAct + Kimi K2.5 | 25.4 |

A rule-based script beats every pure LLM agent on this project's own application. Both
D-023 review rounds predicted `lift_vs_script ≈ 0`; this is published evidence, not a
hunch. **Plan for it: the agent arm is not expected to beat the scripted arm on recovery
rate alone.**

### The rest of the research field

**[read]** `arXiv:2609.23766` TriFleetRCA (IIT Jodhpur, 20 Sep 2026) — *"Hit rate carries a
95% Wilson interval."* Wilson intervals already appear in Kubernetes AIOps. But it scores
root-cause hit rate, not recovery; no control arms, only pipeline ablations; podinfo on
k3d; 100 analyses, n=20 per cell.

**[read]** `arXiv:2511.01166` MicroRemed (3 Nov 2025) — Chaos Mesh injection, LLM emits an
Ansible playbook, **executed automatically with no human approval step**; *"the benchmark
verifies success by assessing whether the system has been fully recovered to its normal
operational state."* No no-op arm, no non-LLM baseline — both comparators are LLM-based.
*A previously reported "Status Verification module" and "100% verification accuracy" could
not be found in the abstract or README. Do not repeat those.*

**[agent]** AIOpsLab (Microsoft, `arXiv:2501.06706`) scores **Mitigation** as one of four
task types; oracle is pod health plus a per-problem state assertion with a settle window.
Its repo reportedly now has `astronomy_shop.py` and injects through the `flagd-config`
ConfigMap — **this project's exact injection mechanism** — but mitigation variants exist
for only ~10 problem families, mostly not the flagd ones. ITBench (IBM,
`arXiv:2502.05352`) scores `% Resolved` on `opentelemetry-demo` in namespace `otel-demo`
via Prometheus alert clearance; GPT-4o 24.79%, and the repo README now says *"all evaluated
models score below 50%"*. Neither has a control arm. Incident-Arena (`arXiv:2610.00648`)
has a do-nothing control at 0.0 in an appendix, a scripted reference fix as a solvability
oracle, LLM-free verifiers and 95% bootstrap CIs. SREGym (`arXiv:2605.07161`) has the
Astronomy Shop and a mitigation stage, but its README documents a `--judge-model`, so
judging defaults to an LLM.

### The open-source field — 23 projects examined **[agent]**

The crowding is all on diagnosis. **Two of twenty-three verify recovery after applying a
fix. Zero gate a rollback on that verification.**

- **HolmesGPT** (CNCF sandbox, 3,949 stars) is the project Sentinel will be compared to.
  Its remediation toolset acts under a scoped ClusterRole with an approval gate — but the
  mutating tool is `run_kubectl_command`, documented as the *"catch-all for everything not
  pre-approved: all mutations, arbitrary exec, non-allowlisted images"*,
  `allowArbitraryKubectlCommands` defaults to `true`, and crucially the docs admit
  **"the approval is enforced by Holmes, not by the server"** — so a token holder bypasses
  it. **That is precisely the defect D-023 found in this project's own RBAC**, in the
  incumbent, admitted in its own documentation. Zero post-action verification; its 150+
  evals grade investigation text against expected strings via an LLM classifier.
- **kubernaut** (37 stars) has the one piece nobody else has: an Effectiveness Monitor
  documented as **"zero AI/LLM calls"**, checking alert resolution, pod health, a SHA-256
  `.spec` hash drift and optional Prometheus pre/post comparison after a 5-minute
  stabilisation window. **But it emits a weighted score, not a gate** — no rollback, no
  escalation on failure, approval optional. One author, rc-only releases.
- **pagerless** (0 stars, created four days ago) is a parallel invention of this skeleton:
  *"the tool name never comes from model output"*, *"A decision binds to the hash the human
  saw"*, and *"the rollout, the GitOps sync, new restarts, and the triggering alert are
  checked by code"*. But its actuator is a pull request someone merges, and verification
  *records* recovery rather than acting on it. No rollback.
- **k8s4claw** (11 stars) is this project's write path almost verbatim: *"keeps the LLM out
  of the cluster's write path"*, *"The agent's ServiceAccount cannot patch workload
  objects"*, LLM may only submit an `ops-intent` annotation, a Go reconciler validates it
  against a five-action allowlist and is the only component that mutates. **No post-fix
  verification of any kind.**
- **NudgeBee** (523 stars) is the only one building on **Temporal** — durable runbooks with
  approval gates, and no verification.
- **The verify-then-rollback loop already exists, without an LLM.** Argo Rollouts
  `AnalysisTemplate`/`AnalysisRun` (3,626 stars) and Flagger (5,436) run exactly this
  project's independent probe, with `successCondition`/`failureCondition`, and **failure
  automatically aborts and reverts** while `Inconclusive` pauses for a human. This is
  mature, battle-tested prior art for the oracle-and-rollback half — and directly reusable
  rather than competing.
- **An approval gate is no longer a differentiator.** HolmesGPT, NudgeBee, Mezmo AURA,
  ongrid, srelens, k8s4claw and pagerless all have one. A *closed declarative verb set* is
  rarer — only srelens, k8s4claw, the K8sGPT Operator (one failure mode) and kubemend
  (Helm values only) constrain the action space; everything popular ships arbitrary
  kubectl or bash behind a confirm prompt.
- Only **kubemend** publishes a reproducible pass rate (29/30, 97%), and it measures patch
  validity, not service recovery.

**[agent]** Two unpublished GitHub projects already have the full three-arm design:
`RoopanshuSD/cloud-remediation-agent` enforces *"a task is valid only if the oracle scores
1 and a no-op agent scores 0"*; `Dhruv-Sharma29/reliable-operations-agent` runs a no-op
responder plus a `noop-wait` variant that **caught a fault which healed itself**, scores a
scripted runbook 30/30, verifies through an independent probe where *"the responder's own
claims are never used for scoring"*, and reports that **in 9 of 60 LLM cases an action
reported success while the service was still broken.** Convergent evolution. Cite them.

**[agent]** Commercially: across ~16 vendors and three hyperscalers, **not one publishes a
verified recovery rate, and not one publishes any counterfactual.** Netflix ChAP has a
control arm but it **controls the fault, not the remediator**. Waymo publishes a difference
with 95% CIs against a *reconstructed* population benchmark; this project's counterfactual
is executable, which is methodologically stronger.

### Dead, and removed from the plan

1. ~~"Nobody centres verified recovery attributable to the agent."~~ SRE-Marathon does.
2. ~~"No LLM judge in the metric" as a differentiator.~~ Already standard here.
3. ~~Wilson intervals as novel for this field.~~ TriFleetRCA, for RCA hit rate.
4. ~~The three-arm design as an invention.~~ SRE-Marathon has no-action plus a rule-based
   Runbook; two GitHub projects have all three arms.
5. ~~The human approval gate as a differentiator.~~ Table stakes in open source now.

### Alive — the repositioned claim

1. **Nothing gates a rollback on an independent probe's verdict.** Two of 23 open-source
   projects verify recovery after acting; none acts on the result. kubernaut scores it;
   pagerless records it. The verify-then-revert loop is mature *only* in non-LLM
   progressive delivery (Argo Rollouts, Flagger), where the thing being judged is a canary,
   not an agent's diagnosis. **Wiring an LLM's proposed remediation into that gate is the
   unoccupied space.** This is M6, and it is now the differentiator in fact, not just in
   the plan's own description of itself.
2. **Enforcement that survives a stolen token.** HolmesGPT's docs concede its approval is
   enforced by the agent, not the cluster. k8s4claw does it properly with a reconciler;
   nobody does it with admission control. D-023's ValidatingAdmissionPolicy makes this a
   concrete, checkable claim against a 4,000-star incumbent.
3. **No benchmark measures a human-gated operator.** Every benchmark found is fully
   autonomous, while every shipped product gates on a human. The industry measures a thing
   it does not ship. Sentinel measures the thing it ships.
4. **A difference of binary verified-recovery proportions with Wilson intervals and a
   pre-registered repeat count.** SRE-Marathon reports a ratio of continuous degradation
   integrals with **no intervals at all**, three runs, and a disclosed seed spread of
   7.3–20.1 on a 100-point scale. The statistical discipline in §8 is a genuine
   contribution against these specific papers.
5. **A user-facing SLO probe as the oracle.** AIOpsLab uses pod health, ITBench uses alert
   clearance, kubernaut uses pod health plus spec drift. A synthetic checkout transaction
   is a more honest signal than any of them.

### Consequences

- **"Read neither before M5" is dead.** Reading prior art before M1 closes is a
  prerequisite. SRE-Marathon's fault taxonomy and Runbook are directly reusable as D-023's
  blind baseline.
- **Evaluate Argo Rollouts `AnalysisTemplate` before hand-rolling the oracle and the
  rollback trigger** (M1/M6). It already does probe-decides-then-reverts. Reusing it is
  cheaper than writing it and strengthens the claim, because the novelty is the LLM
  proposal entering that gate, not the gate.
- Report `Degrad.Level` alongside attributable recovery so the numbers are comparable to a
  published leaderboard. Measure against ITBench and SREGym for external credibility.
- The M10 ADR becomes a positioning document against named work, not a greenfield claim.
- Unverified and worth an hour each, tracked in `OPEN_QUESTIONS.md`: whether ITBench's
  resolution check is harness-side or agent-side; whether AIOpsLab's astronomy-shop
  problems have mitigation variants; whether kubernaut's Effectiveness Monitor ships.

## D-024 — The product layer goes in: users, non-goals, trust boundaries, versioning
**Decided by:** the user, overruling the drafting agent   **Date:** 2026-11-20
**Verified by:** NOT VERIFIED — plan change only. One claim inside it is a property of
Temporal, not of this repo, and is marked as needing a test at M6.
**Status:** active — supersedes the "deliberately not changed" clause of D-023. The rest
of D-023 stands.

D-023 declined to add personas, tenancy and a release strategy, on the grounds that all
three jurors listed them because they had been asked a product-doc question, and that a
solo learning project should not pad its plan to satisfy a rubric. The user rejected that
reasoning and asked for them. They are now §11 of `docs/PLAN.md`.

The user was right, and the drafting agent's reasoning was wrong in a specific way worth
recording, because it is a failure mode an agent will repeat:

1. **It bundled three unlike things under one dismissal.** "Personas, multi-tenancy and
   release strategy" are not one category. Two of them turned out to be load-bearing.
2. **It missed a hard technical constraint by filing it under product paperwork.**
   "Release strategy" for this system means **Temporal workflow versioning**, and an
   incident workflow in this design sits paused at human approval for *hours*. Deploying a
   worker underneath an in-flight workflow replays its history against new code; if the
   shape changed, the replay is non-deterministic and the incident corrupts. That is a
   constraint on M6's design, and nothing in the plan mentioned it. Finding it required
   writing the section the agent argued against writing.
3. **Non-goals are cheap and load-bearing in a long plan.** Seven of them now exist, and
   §11.2 is the thing a future milestone has to argue against. The plan had eleven
   milestones and no written list of what it refuses to become.

What went in, and why each earns its place rather than filling a template:

- **§11.1 users and jobs.** Primary user is the on-call engineer on a small team; the
  secondary user is the engineer deciding whether to trust an AI operator at all, which is
  who the README's numbers are actually written for. That second reader is the reason the
  control arms exist, and naming them changes what the README leads with.
- **§11.2 seven numbered non-goals**, including "not autonomous" (CI auto-accept is a test
  harness, not a product mode) and "not a diagnosis-accuracy project" (RCAEval is
  secondary; naming the cause without fixing it does not meet the claim).
- **§11.3 six trust boundaries, tabulated.** This is the section that pays for itself: the
  RBAC shape and the admission policy of §2 are now *derivable* from B1–B3 rather than
  asserted. B4 (the model provider is an untrusted sink) and B5 (telemetry is an
  attacker-controlled source) were both already true and both unwritten.
  **Tenancy is deferred as a feature and settled as a schema decision:** incident and audit
  tables carry a `target` key from the first migration, constant for now, because adding a
  discriminator to an append-only audit log later is a migration no one wants to write. One
  column now, the feature never or after M10.
- **§11.4 what Sentinel does when Sentinel is broken.** Default: **escalate and stop.**
  Most importantly it degrades *closed* — if the oracle is unreachable, nothing may be
  called recovered, because that is the central claim. This **resolves** the open question
  "What does Sentinel do when Sentinel is down?" raised by D-023's review and recorded in
  `OPEN_QUESTIONS.md`.
- **§11.5 versioning.** The rule is that an in-flight incident completes on the code it
  started with, via worker build IDs or `patched` guards. **M6 carries a named test:** start
  an incident, pause at approval, deploy a changed worker, approve, and it must complete —
  break-verified by making a non-deterministic change and watching the test fail. Write-verb
  schemas are versioned too, and an idempotency key is honoured only for the same verb
  version, because a replay across a schema change is a new write, not a no-op.
  Sentinel's own release gets no canary: there is one deployment and no second population,
  so a canary would be theatre. The gate is smoke-then-weekly-no-regression instead.
- **§11.6** records which contracts deliberately land later and with which milestone's
  gate, so "not written yet" is distinguishable from "forgotten".

Still not added, and this time with a reason that survives the above: nothing about
multi-cluster operation, and no canary or staged-rollout machinery. Both are features of a
second deployment that does not exist. §11.3 says what would change if one ever did.

## D-023 — The ruler, hardened: what the design review changed
**Decided by:** the user, authorising the changes; Claude Opus 5 (Claude Code) running the
review and drafting   **Date:** 2026-11-20
**Verified by:** NOT VERIFIED — plan change only, no code changed. Two factual claims
inside it *were* checked against Kubernetes semantics and are marked below; everything
else is a design decision awaiting implementation at M1/M6.
**Status:** active — amends D-020 and D-022 (v2.1 stays the plan of record; this is v2.1's
second amendment, not a v3)
**Partly superseded:** the "What was raised and deliberately not changed" clause below was
overruled by the user; see **D-024**. Changes 1-22 stand.

An independent design review was run over the plan: three jurors on separate vendors
(OpenAI Codex `gpt-5.6-terra`, Groq `gpt-oss-120b` open-weights, Anthropic Claude Opus),
same brief, no cross-talk, in two rounds — round one on the metric and scope, round two on
architecture, feasibility and completeness. All three rounds-two verdicts were
**SOLID BUT INCOMPLETE**. Full briefs and verdicts were session artifacts, not committed;
the findings that survived are below.

**The Claude juror shares this file's drafting model and is therefore a correlated voice,
not independent corroboration.** It produced the most specific findings. Two of them were
checkable and were checked; the rest are recorded as design changes on their merits.

### What the review confirmed, and must not be traded away

Unanimous, and the reason the plan survives the review intact in shape: the oracle-first
admission rule for a fault class, enforcement that lives outside the model, and the
statistical rules fixed before any number exists. No amendment below weakens these three.

### Changed — the write path

1. **RBAC alone does not enforce the closed verb set. Verified: it cannot.** Kubernetes
   RBAC grants verb-on-resource (`patch deployments`, `update configmaps`); it has no
   field granularity, and "roll back to a named revision" is not a verb — it is a
   client-side patch of the pod template. As written, the closed set was enforced by
   Sentinel's own MCP server code, which holds the token, so the claim "a prompt can be
   summarised away; a ServiceAccount cannot" was weaker than the plan stated. M6 adds a
   **ValidatingAdmissionPolicy** (CEL) bound to the agent ServiceAccount, allowing changes
   only to the pod-template image and `replicas`, and to the flagd ConfigMap pinned by
   `resourceNames`. This is enforcement outside Sentinel's code, which is what the rule
   always meant. It is GA on the pinned k3s 1.35.
2. **`RollbackDeployment` is not idempotent as specified. Verified.**
   `kubectl rollout undo --to-revision` creates a *new* revision on every invocation, so a
   replay mutates. It is re-specified as a compare-and-set patch of the pod template to the
   target revision's spec: already-at-target is a no-op.
3. **`SetFlag` is a read-modify-write of one shared ConfigMap.** Concurrent incidents — or
   the injector racing the agent — lose updates. It takes `resourceVersion` optimistic
   concurrency and retries on conflict.
4. **`ApplyConfig` is dropped from the M6 verb set.** An open-ended verb inside a set whose
   whole purpose is to be closed. If a real fault class needs it, it returns with a schema
   naming the exact keys it may write. Three verbs at M6.
5. **Declarative intent is not the same as the cluster's side effects.** Each verb records
   its preconditions and the postcondition the oracle or the API server must show. Rollout
   reconciliation and admission webhooks can produce effects the request did not name.

### Changed — the ruler (M1)

6. **The baseline is no longer told the fault class.** It was a scripted runbook that
   applied "the known flag or revision" for the injected class — which made it an oracle
   upper bound, not a baseline, and drove `lift_vs_script` toward zero or negative by
   construction. It becomes a **blind heuristic: revert the most recent change**, with the
   same observability access the agent has and no access to `ground_truth`.
7. **A fault class is admitted to the primary score only if the blind baseline can fail
   it.** New hard cases are required: two flags flipped at once, a bad revision that is not
   the newest, a benign decoy change landing beside the harmful one. A class the blind
   revert always fixes measures nothing about an agent.
8. **The oracle moves out of the system-under-test's failure domain.** Probe, Sentinel and
   the demo on one k3d node means CPU-pressure faults can turn the probe red independently
   of the injected fault. The probe runs off-cluster, or on a reserved node. The demo's own
   load generator is turned off so the probe's traffic is the only traffic.
9. **The recovery deadline per fault class is measured at M1, not chosen.** A deadline
   picked by hand will roll back correct-but-slow fixes — flagd ConfigMap propagation and
   pod restarts both take real time. M1 measures time-to-green for the legitimate remedy
   per class and sets the deadline from that distribution.
10. **Duplicate mutations are counted by an outside witness.** The k3d apiserver audit
    policy is enabled and mutation counts come from it. Sentinel's own append-only ledger
    cannot see a duplicate created by a crash between the cluster write and the ledger
    write — which is the exact window the M6 gate is about.
11. **The audit log starts at M1/M2, not M6.** The evidence needed to justify a diagnosis
    and to measure leakage exists from the first tool call, not from the first write.

### Changed — state, durability and statistics

12. **Temporal gets its own database.** "Postgres + pgvector, one store for state, queues
    and vectors" was wrong: Temporal owns its persistence schema, and mixing it with
    application migrations, vector workloads and scoring state couples blast radius and
    maintenance. Separate database (same server is fine locally). Temporal owns queueing;
    the application does not also have queues.
13. **Temporal is the only durability system.** LangGraph's own checkpointer is turned off.
    A Temporal retry re-runs the whole diagnosis activity — double cost and possibly a
    different hypothesis — so the activity result is cached on an attempt-invariant key and
    the activity heartbeats.
14. **The nightly full suite is not nightly.** 20 recoveries x 3 arms x the actionable
    classes, at ten to twenty minutes per trial including reset, is tens of cluster-hours.
    Nightly runs the smoke suite; the full-n suite runs weekly, and the budget gate moves
    with it.
15. **Trials are not iid, and the intervals say so.** Back-to-back trials on one cluster
    share warm pods, caches and Kafka backlog. M1 specifies reset hygiene between trials
    and randomised arm order, and the published interval is stated for what it is:
    reliability on a frozen fault set, not generalisation to unseen faults.
16. **The model version behind every run is recorded.** A hosted provider can change the
    model behind a name, which would read as a regression in the weekly gate.
17. **Cost ceilings and log redaction move before M3, not M9.** Raw telemetry starts
    leaving for a third-party provider at M3; redaction arriving at M9 is six milestones of
    egress. Per-run budget ceilings land with the first agent, not with the governance
    milestone.

### Changed — memory and leakage

18. **Retrieval is in scope for the leakage scanner.** Incident memory and postmortems
    built from earlier injected trials will retrieve "flag X, reset X" on the test set.
    The scanner reads retrieval results, not only tool outputs, and memory contents are
    controlled by the frozen dev/test split or reset per trial. Without this, M4 onward
    silently invalidates the primary score.
19. **Recorded, not solved: the models have seen this demo.** The OpenTelemetry demo's
    flag names and service topology are near-certainly in pretraining data, so diagnosis
    may be recall rather than reasoning. Nothing in the current design distinguishes them.
    Tracked in `OPEN_QUESTIONS.md`; a flag-renaming experiment is the cheapest probe.

### Changed — scope and prior art

20. **Prior art is read before M1 closes, not before M5.** Specifically **AIOpsLab**
    (Microsoft) and **ITBench** (IBM), which the review claims already inject faults into
    microservice demos — possibly this one — and already score mitigation. **This claim is
    UNVERIFIED and came from the correlated juror in both rounds.** Verifying it is the
    next action. If it holds, the novelty claim in §1 narrows and the ADR says so.
21. **M8 (cloud: EKS, ArgoCD) and M9 (OPA, per-step routing) are deferred past M10.**
    Unanimous across both review rounds. k3d plus Helm already carries the claim, and the
    admission policy in change 1 does what OPA was there for. **M5 (swarm) is deferred
    until M3 shows a measured shortfall a swarm would fix.** The console stays at
    evidence / proposal / approve / reject / outcome.
22. **The business-impact number (on-call minutes saved) is removed from the ten numbers**
    until something measures it. It was already admitted as unsolved in
    `OPEN_QUESTIONS.md`; carrying it as a headline number was aspirational.

### What was raised and deliberately not changed

- **The seven-layer frame is descriptive, not an ownership model**, and "L3 Memory" bundles
  curated knowledge, a derived service graph and operational state. True, and it stays:
  the frame is a learning map, and the ownership that matters is specified per milestone.
- **No personas, no multi-tenancy, no release/canary strategy, no jobs-to-be-done.** All
  three jurors listed these as missing from a product design document. They are correctly
  missing from a solo learning project and are not added. The contract-shaped gaps from the
  same lists — workflow states, the approval signal schema, MCP tool schemas, table
  ownership, and Sentinel's own degraded behaviour — are real and land with the milestone
  that needs them.

## D-022 — Pin the OpenTelemetry demo Helm chart; confirm flags live
**Decided by:** Claude Sonnet 5.5 (Cursor), starting M1
**Date:** 2026-10-27
**Verified by:** `helm search repo open-telemetry/opentelemetry-demo --versions` on this
host returned chart **0.42.6** / app **3.1.0** as the current latest. Cluster path
verified 2026-10-27 by Grok 4.6 (Cursor): `make cluster-up` left helm release
`otel-demo` **deployed** on context `k3d-sentinel` (API `https://127.0.0.1:6550`);
`GET /` and `GET /feature/` on the forwarded shop returned 200; flag names were read
from configmap `flagd-config` and the Flagd-ui HTML and recorded in
`OPEN_QUESTIONS.md`. The kubelet `registry-qps` extraArgs in `chaos/k3d.yaml` were
added after this cluster existed — they are the intended fix for "pull QPS exceeded"
on a fresh create, not the path this session used (this session `crictl pull`-ed the
remainder).
**Status:** active

M1's shop is the Helm chart `open-telemetry/opentelemetry-demo`, not a hand-rolled
manifest and not docker-compose. The version is an argument to `helm upgrade --install`
in `chaos/up.ps1`. Bumping it is a deliberate commit, not a silent `helm repo update`.

k3d cluster name is `sentinel`. Demo namespace is `otel-demo`, so later Sentinel RBAC
cannot accidentally share a namespace with the target.

---

## D-021 — Milestone work lands through a pull request
**Decided by:** the user, recorded by Claude Sonnet 5.5 (Cursor)
**Date:** 2026-10-21
**Verified by:** n/a — process. First use is M1.
**Status:** active

From M1 onward, **major work goes through GitHub PRs**, not a direct push to `main`. A
milestone may be one PR or several; each PR is still one logical change. Small
documentation-only updates (handover, a decision entry, a README status line) may still
land on `main`.

Each of those PRs gets an **explainer pass**: an explore agent that does not write the
feature, and whose only job is to walk why / design / architecture / code so a human
can review without reverse-engineering the diff. The walkthrough goes in the PR body.

M0's history is already on `main` (pushed at the user's request before this rule). It is
not rewritten.

---

## D-020 — Plan v2.1: measure attributable recovery, then defer the rest
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** n/a — a plan. Nothing here has been built. The decisions are recorded so
M1 is not free to re-litigate them in code.
**Status:** active — amends D-008 (v2 kept at `docs/PLAN-v2.md`)

v2's finish line (the service is healthy, and the agent can prove it) stands. The ruler
did not. This entry records the amendments in `docs/PLAN.md` v2.1:

1. **Widen the remedy set, do not score injector-removal.** Primary-score faults are
   flagd flags the OpenTelemetry demo already ships and known-bad deploys. Chaos Mesh
   stays for infrastructure faults and for a test that the agent cannot delete experiment
   CRs. Pod-kill is a control-arm class (it self-heals).
2. **Three arms.** Agent, no-op, non-LLM baseline. The published number is
   recovery(agent) − recovery(no-op), with lift vs baseline beside it.
3. **Leakage is a test.** `ground_truth` is a separate database role. Every tool output
   is scanned.
4. **RCAEval is RE2-OB + RE3-OB.** There is no OTel-demo subset. Confirm the manifest
   before writing a loader; budget a parquet replay adapter. RE1 is out of scope.
5. **Statistics before scores.** n ≥ 20 per actionable class before a rate is quoted;
   Wilson 95% intervals; dev/test split frozen at M3; flake-tolerant CI.
6. **Audit log and injection suite move to M6**, ahead of write access. M9 keeps OPA,
   redaction and the LiteLLM proxy.
7. **Temporal owns incident control flow.** LangGraph is the diagnosis graph inside a
   Temporal activity. Write tools are four declarative verbs (`SetFlag`,
   `RollbackDeployment`, `ScaleDeployment`, `ApplyConfig`), each idempotent.
8. **Deferred until after M10:** the state ledger, standing approvals, the referee, and
   extracting `src/harness/`.
9. **Hours start being recorded at M1.** M0's 8-hour estimate was not measured. Remaining
   effort in v2.1 is a new forecast (~164 hrs), not a tighter measurement of v2's 166.

The two questions the audit left for a human are answered here, because the remediation
plan specified the answers and asked that this work not stop: widen the four-verb set;
keep the referee and ledger out of the first release.

---

## D-019 — Vendor the two documents the rules depend on
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** n/a — copies. The files exist at the paths CLAUDE.md and CONSTRAINTS.md
now name.
**Status:** active

`CLAUDE.md` and `CONSTRAINTS.md` required `../agentic-program/docs/01-conventions.md` and
`02-definition-of-done.md`. Those files are not in this repository. A clean clone of
Sentinel could not load the rules the working agreement tells an agent to follow.

Copied, unchanged, to `docs/inherited/`. Deviations from them still go in `OPEN_QUESTIONS.md`.
If `agentic-program` changes them, bring the change here as a commit.

---

## D-018 — Renumber deferred revisit points after the v2 milestone shift
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** n/a — documentation. Does not change any code.
**Status:** active — supersedes the revisit-at-M8 wording in D-003 and D-004

v2 inserted a cloud milestone at M8 and shifted governance and routing to M9. Several
decisions written against the v1 numbering were left pointing at the old numbers:

| Decision | Was | Is |
|---|---|---|
| D-003 LiteLLM proxy | revisit at M8 | revisit at M9 |
| D-004 two-tier routing | "L1 and M8" | L1 and M9 |
| ROLLBACK audit-log template | M8 | M6 (moved ahead of write access in v2.1) |
| OPEN_QUESTIONS cost-reconciliation / proxy | M8 | M9 |

The original entries are left as written (CONSTRAINTS #14). This entry is the correction.

---

## D-017 — The image is built from the lockfile, runs as non-root, and binds to loopback
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** each claim checked against the running system, not the file. Ports:
`docker compose ps` shows `127.0.0.1:…`, `/health` returns 200 on loopback and the machine's
LAN address (192.168.86.132) now refuses both :8000 and :5432. User: uid 10001 in both
images. Runtime image: `pytest`, `mypy`, `ruff`, `testcontainers` all absent, no `tests/`
directory, `sentinel.api` imports. Lock: adding a dependency absent from `uv.lock` makes
the build fail with "The lockfile at `uv.lock` needs to be updated, but `--locked` was
provided". Whole gate under the non-root user: `make check-docker` passes (lint, strict
typecheck, preflight, 53 tests).
**Status:** active — corrects D-007-era claim, see below

**I got this wrong in August and the record should say so.** When I committed `uv.lock` on
2026-08-29 my commit message said it made Docker builds reproducible. It did not: the
Dockerfile never copied it, so the lock was inert and every build re-resolved from
`pyproject.toml`'s ranges. Installed versions happened to equal the locked ones when checked
today, but only because both were produced close together in time; the lock was not an input.
I asserted a property without checking it, which is CONSTRAINTS #1.

Changes:
- **Lockfile is an input.** `COPY uv.lock`, and `uv sync --locked`, so a stale lock fails the
  build instead of silently re-resolving.
- **Two images from one Dockerfile.** `dev` (what compose runs: dev dependencies and tests)
  and `runtime` (no dev dependencies, no tests). `runtime` is the last stage, so a plain
  `docker build .` yields the one that cannot be mistaken for a development image.
- **Non-root.** uid 10001. Nothing here needs root, and a process that can be talked into
  running code should not hold it.
- **Loopback only.** Postgres (default password `sentinel`), Jaeger and the API were published
  on every interface. The API is unauthenticated and spends the provider quota per request.
  Authentication is M9; until then it must not be reachable from the network.

**Not done:** the runtime image has been built and inspected but not run as a deployment;
there is no CI building it yet (M8). Pinning the base image by digest is also left for M8.

---

## D-016 — The test suite may only run against a database named for testing
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** the hazard was observed, not inferred: after several suite runs the dev
database held 25 fake-model alerts, visible in `make fallback-rate`. After the change, running
the suite with the dev database as the target is refused at fixture setup with a clear message
and the 25 rows were still there afterwards. Two breaks (guard accepts anything; guard fooled
by a name merely ending in "test", e.g. `latest`) each failed the safety tests.
**Status:** active

`make test-docker` pointed the suite at the compose database the running app uses, and the
`pool` fixture truncates `alerts cascade` before each test. Running the tests destroyed
development data and filled it with fixtures. Harmless at M0, because the data was
disposable; M1 adds ground-truth tables with a foreign key to alerts, and a cascade would
take them with it.

Now: `make test-docker` uses a separate `sentinel_test` database, created on demand. The
suite refuses to start unless the database is named `test` or ends `_test`, checked twice —
against the URL at session start and against `select current_database()` immediately before
the truncate, since the second is what the server actually says. It is a refusal, not a
convention, because a convention is precisely what the old target violated.

Cleanup done as part of this: the 25 polluting rows and one live verification row were
removed from the dev database with `truncate alerts cascade`.

---

## D-015 — Preflight has a strict mode, because SKIP is the wrong answer in CI
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** 3 of 4 tests failed first (the fourth passed immediately, which was itself a
finding: see below). Two breaks — strict ignoring SKIP, and a missing model no longer failing
— each failed exactly the test naming them. Real runs: with a key, plain and strict both pass;
keyless, plain preflight exits 0 (SKIP) and strict exits 1.
**Status:** active

Preflight reports "could not check" (no API key, Ollama down) as SKIP and exits 0. That is
right for a developer without a key and wrong for CI: a clean checkout with no credentials
would run the whole gate, print two SKIPs, and go green having verified nothing — the exact
scenario preflight was written for (D-005). `--strict` makes a check that could not run a
failure, so green means the models were actually asked about. `make check-docker-strict` is
what CI should run; plain `make preflight` and `make check-docker` are unchanged.

**Finding for the docs phase:** the fourth test pins that a keyless run SKIPs. That passed
before any change, and it contradicts BUILD_LOG 2026-10-15, which records a
`FAIL ... NOT listed` for the keyless clean-clone scenario. By the code, that output cannot
have come from a keyless run. It needs reproducing and the log correcting by a superseding
entry (CONSTRAINTS #14 forbids editing it).

---

## D-014 — The fallback is an explicit signal, not an inference from the model name
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** 5 tests failed first. Five breaks (naive name comparison; provider signal
removed; span attribute removed; warning log removed; flag not persisted) each failed the
tests naming them. **One break initially survived** — removing the provider signal left all
30 tests green — which showed that signal was untested, not unnecessary; a test for the case
only it can detect was added, and the break then failed it.
**Status:** active

"Check the `model` field, never just the status code" was the repo's standing advice for a dead
primary (CLAUDE.md rule 3, HANDOVER, README). It does not work: the Groq primary answers
`openai/gpt-oss-120b` to a request for `groq/openai/gpt-oss-120b`, so a healthy primary
differs from its own request by a prefix on every call, and "compare them" cannot tell health
from failure. The answering provider is read from `custom_llm_provider`, falling back to the
requested name only when it is absent (the two paths disagree; see D-013).

`fallback_used` is now on the span (`sentinel.fallback_used`), in the log (a `llm.fallback`
warning), in the response, and persisted, so the rate is a query: `make fallback-rate`.

**Honest limits.** One detection case rests on a *synthetic* response (a dated model name from
a cross-provider fallback) because no OpenAI key was available; `tests/recorded.py` labels it.
Replace it with a real capture when one exists. There is still no alert on the rate; that
belongs to M9. Until then the signal exists and is visible, but someone has to look.

---
## D-013 — Cost can be unknown, failures are ledger rows, empty answers are errors
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** 8 tests failed first for the stated reasons (one was literally `assert 0 is
None`: an unpriceable model recorded as free). Six independent break-verifications each
failed exactly the tests naming that behaviour. One live request on the real stack:
`openai/gpt-oss-120b`, 141 µ$, `cost_source=litellm`, `finish_reason=stop`, one row, repeat
delivery deduplicated.
**Status:** active

Three quiet failures corrupted the ledger that "cost per incident" and M9's budget ceiling
will be computed from:

1. `_extract_cost` returned 0 on any error, so *unknown* and *free* were one number. Now
   `None` plus a `cost_source` (`litellm`, `local`, `unknown`). A local model is free by fact
   and recorded as such; the run total reports `unknown_cost_calls` so a floor is never
   presented as the answer.
2. A failed model call left no row, though `queries.py` said it must. It now does.
3. An empty completion was stored as a hypothesis. Reasoning models spend completion tokens
   thinking (36 of 46 in a recorded call), so a small `max_tokens` can leave nothing to say.
   Empty with `finish_reason=length` is terminal (retrying the same budget cannot help);
   empty otherwise is retriable; truncated-but-non-empty is kept and flagged.

**Found by checking the API, not assuming (CONSTRAINTS #2):** the answering provider cannot
be read one way. Groq's response has `custom_llm_provider=None` and a prefix-stripped
`model`; the Ollama fallback keeps its prefix, sets the provider, and still reports the dead
primary in `litellm_model_name`. Both shapes are recorded in `tests/recorded.py` so the tests
run against what LiteLLM really returns rather than a remembered guess. This is the same
class of error as D-005, and it is why those fixtures exist.

**Recorded unfinished:** `fallback_used` is not yet an explicit signal; that is the next
change, and it builds on the provider resolution added here.

---

## D-012 — No database connection is held across a model call
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** reproduced first — with a pool of 10 and 25 concurrent alerts, peak
concurrency inside the model call was exactly 10, and one connection was busy during the
call. After the change both tests pass; putting the call back inside a held connection fails
exactly those two tests and nothing else.
**Status:** active

The handler borrowed a connection for the whole request, including the model call, so each
in-flight alert pinned one of ten connections for as long as the model took (39 s for the
local fallback). The pool, not the model, was the concurrency ceiling, and the M10 load test
runs 20 concurrent incidents.

The handler is now three short database phases (claim, record, read back) around one model
call that holds none. No schema change; reversal is `git revert`.

**Still true, and not fixed here:** the route answers synchronously with the hypothesis. That
contract cannot survive M6, where an incident is a durable workflow that may wait hours for
approval. It will change to "accepted" then. The `api.py` docstring now says so rather than
claiming the move to LangGraph is "a move rather than a rewrite".

---

## D-011 — Alert identity comes from the alert, with an explicit `run_id` still winning
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** failing tests first (two of six failed for the stated reason), then four
separate break-verifications, each failing exactly the one test that names the broken
property: no derivation, no UTC normalisation, `starts_at` omitted from the key, `source`
omitted from the key.
**Status:** active

The idempotency invariant held only for senders that invent a UUID. Real ones do not:
Alertmanager sends a `fingerprint` and `startsAt` and repeats the notification, so every
redelivery got a fresh `uuid4` and opened a duplicate incident. The old test supplied the
one thing a real sender never does.

Identity is `(source, fingerprint, starts_at)`: the same firing redelivered collapses, the
same alert firing again later is a new incident, and an explicit `run_id` still wins. With
none of those, the alert gets a random id and is not deduplicated.

Rejected: hashing the summary as a last resort. It would silently merge next week's outage
into this week's, which is worse than a duplicate.

Not done: accepting Alertmanager's full grouped webhook body (a list of alerts under one
`groupKey`). That is an adapter, and the real shape should be confirmed against a live
Alertmanager before any code depends on it (CONSTRAINTS #2). It belongs with M1, when a real
alert source exists. Also open: one id still serves as both "alert" and "incident", though
several alerts usually fire for one incident. Revisit at M3.

---

## D-010 — An alert's arrival and its investigation are separate states
**Decided by:** Claude Sonnet 5.5 (Cursor), executing the audit remediation plan
**Date:** 2026-10-21
**Verified by:** reproduced first — a failing test showed the retry returning `200`
`deduplicated` with no investigation and the log reading `alert.stored` then
`alert.deduplicated`. Then fixed, then break-verified twice: skipping the claim fails only
`test_retry_after_model_failure_reaches_the_model`; letting the claim ignore status fails
`test_concurrent_duplicate_delivery_calls_the_model_once` (message: "the model was called 2
times") and the original idempotency test.
**Status:** active

The M0 handler told callers to retry a failed model call (`503` + `Retry-After`) and then
turned the retry away: the alert row already existed, so `ON CONFLICT DO NOTHING` was read as
"already handled". The invariant test for that path asserted only that the alert survived. It
did not assert that a retry could succeed, so the contract was broken while green.

Fix: a status column (`received` → `investigating` → `investigated`) and a lease. The request
that inserts the row owns the claim. A conflicting delivery must win `CLAIM_ALERT` before it
may call the model; one `UPDATE` is the mutual exclusion. On any failure the claim is
released so the retry works; a dead worker's claim expires after `claim_lease_s` (180 s, above
the slowest legitimate primary-timeout-then-fallback).

Rejected: deleting the alert row on failure. That violates invariant 1 (an alert is never
lost to a provider outage), the property the row exists to guarantee.

**Spec impact, for the human:** `SPEC.md` says it is never edited by a coding agent, so it is
untouched. It needs one added line under "Failure scenarios": *model failure then retry →
the retry is investigated, not deduplicated.*

---

## D-009 — Remove the vendored kfc spec-workflow rather than adopt it
**Decided by:** Claude Opus 5 (Claude Code), at the user's direction
**Date:** 2026-10-15
**Verified by:** n/a — tooling removal. `make check-docker` unaffected; nothing in the
repo referenced it.
**Status:** active — reverts `e221af4`

`.claude/agents/kfc/*` was vendored on 2026-08-30 and never used. Every file still carried
its 2026-07-31 download timestamp, `.claude/specs/` was never created, and no README, plan,
decision, handover or Makefile target referenced it. It is upstream Kiro-For-Claude-Code
boilerplate, unadapted.

Running it as-is would have conflicted with this repo's own rules in ways that are concrete,
not stylistic:

| kfc requires | This repo requires |
|---|---|
| `{module}.test.ts`, Jest, TypeScript interfaces | Python 3.12 and `pytest` |
| A "Mock Strategy" per test doc | `CONSTRAINTS.md` #3 — never mock the datastore |
| Done = flipping `- [ ]` to `- [x]`, running nothing | `CONSTRAINTS.md` #1 — never claim it works without running it |
| Bans deploy, perf-measurement and end-to-end tasks | DoD Gates 1 and 3 require them; v2's premise is an executed, verified fix |
| Writes only to `.claude/specs/` | The attribution rule — decisions recorded here |
| "Do not tell the user which step we are on" | Always report a failing gate plainly |
| `spec-judge` deletes every candidate it reviewed | Supersede an entry; do not rewrite it |

It also scored candidate documents 25% on **Innovation**, the wrong target for a repo built
around verification, and would have stood up a second planning hierarchy competing with
`SPEC.md` + `docs/PLAN.md` — the failure `D-007` already ruled against.

Adapting it would mean rewriting `spec-test.md`, `spec-impl.md` and the task-exclusion list
in `spec-tasks.md` before first use. The repo already has a working spine: `SPEC.md` →
invariants → break-verified tests → five gates. `e221af4` was deliberately structured as a
single revertible commit for exactly this outcome.

---

## D-008 — Sentinel v2: verified recovery, governed state, cloud as a milestone
**Decided by:** the user, with Claude Opus 5.5 (Claude Code) drafting
**Date:** 2026-10-12
**Verified by:** NOT VERIFIED — plan change only; no code changed
**Status:** active — supersedes the v1 plan (kept at `docs/PLAN-v1.md`)

v1 aimed at diagnosis accuracy on RCAEval and stopped at a proposed fix. That made the
core a classifier in a crowded category (HolmesGPT, opensre, ongrid, Datadog Bits AI).
v2 moves the finish line to verified recovery: the agent executes an approved fix and an
independent SLO probe confirms it, with automatic rollback otherwise. It adds a governed
state ledger (after arXiv 2606.30306), enforcement through Kubernetes RBAC and a held-out
referee rather than prompts, and a cloud/GitOps milestone (Terraform, EKS, Helm, ArgoCD,
GitHub Actions), because the user wants the project to run end to end, from model to
cloud. Reusable code is marked off in `src/harness/` for a possible second project
(Apprentice); it is not extracted until one exists.

M0 is unaffected. RCAEval stays as the secondary diagnosis score. Milestones go from ten
to eleven, about 142 to 166 hours.

---

## D-007 — Adopt four collaboration documents, defer the rest
**Decided by:** Claude Opus 5 (Claude Code), at the user's direction
**Date:** 2026-08-30
**Verified by:** n/a — process decision
**Status:** active

The AI Collaboration Field Guide proposes nine documents. Adopting all nine would repeat
the failure that made `agentic-program/` unreadable: documentation volume outrunning the
work it describes.

Adopted now: `HANDOVER.md`, `DECISIONS.md`, `CONSTRAINTS.md`, `ROLLBACK.md`. Each closes a
gap that has already caused a real failure in this repo.

Deferred with explicit triggers in `OPEN_QUESTIONS.md`: `FLOW.md` (at M3),
`BUG.md`/`FEATURE.md` (when `BUILD_LOG.md` stops scaling), OpenLLMetry (evaluate at M3).

Rejected: a separate `ARCHITECTURE.md`. `README.md` and `docs/PLAN.md` already cover it;
a third copy would drift out of sync with both.

---

## D-006 — Primary model is `groq/openai/gpt-oss-120b`
**Decided by:** Claude Opus 5 (Claude Code)
**Date:** 2026-08-30
**Verified by:** live request — `investigations[0].model` = `openai/gpt-oss-120b`,
cost 178 µ$, matching Jaeger span and Postgres row
**Status:** active — supersedes D-005

`llama-3.3-70b-versatile` does not exist on Groq. `GET /v1/models` with a real key returns
no Llama models at all; Groq's own docs page still lists it. Docs lag the API.

Apache-2.0 open weights, despite `openai/` in the identifier. `qwen/qwen3.8-27b` is the
alternative if that naming ever causes confusion.

**The lesson, generalised:** an authoritative answer comes from the API you are about to
call, not from prose about it. Now enforced by `make preflight`.

---

## D-005 — Primary model set to `groq/llama-3.3-70b-versatile`
**Decided by:** Cursor agent (model/version not recorded — itself the problem)
**Date:** 2026-08-30
**Verified by:** **NOT VERIFIED.** Config changed and committed; never executed.
**Status:** superseded by D-006

The model did not exist. The change looked correct in review, was committed, and broke
silently — the fallback absorbed the failure and every request still returned `200 OK`.

Two failures compounded: an unverified change, and no record of which agent made it. This
entry is why the attribution rule at the top of this file exists.

---

## D-004 — Both models are open weights; the split is hosted vs local
**Decided by:** Claude Opus 5, corrected after the user challenged it
**Date:** 2026-08-30
**Verified by:** n/a — design decision, reflected in `config.py` and `docs/PLAN.md`
**Status:** active

The M0 scaffold shipped `primary_model = "anthropic/claude-sonnet-5"` — a careless default,
not a decision, and contrary to the project's premise. It also meant the primary path never
executed once, since no key was present.

Open-weights, local-vs-hosted, and free-vs-priced are three independent properties. An open
model on a priced endpoint is what exercises the cost path; a closed model was never
required. The two-tier split in L1 and M8 means small-local vs large-hosted.

---

## D-003 — LiteLLM SDK, not the LiteLLM proxy
**Decided by:** Claude Opus 5
**Date:** 2026-08-29
**Verified by:** live fallback fired and was visible as `gen_ai.response.model`
**Status:** active — revisit at M8

The proxy is another service to run for identical M0 behaviour. Lost: central per-key spend
caps and a shared cache. Both are the point of M8, so it moves then.

---

## D-002 — Jaeger at M0, not Langfuse
**Decided by:** Claude Opus 5
**Date:** 2026-08-29
**Verified by:** trace inspected end to end; span attributes confirmed via Jaeger API
**Status:** active — revisit at M3

Self-hosting Langfuse v3 needs ClickHouse, Redis and MinIO alongside Postgres — four extra
services before any agent code exists. Jaeger is one container and speaks OTLP natively.
Lost: prompt-level inspection and cost dashboards. Cost is captured in Postgres regardless,
so the M0 gate is unaffected. Instrumentation is standard OTel, so this is an exporter
change, not a rewrite.

---

## D-001 — Sentinel is one repo with ten milestones, not fifteen projects
**Decided by:** Claude Opus 5, at the user's direction
**Date:** 2026-08-29
**Verified by:** n/a — programme decision
**Status:** active

`agentic-program/` taught the same seven layers through fifteen disconnected projects.
Nothing composed, so nothing stuck, and the user could not read it. One system where each
milestone visibly depends on the last replaces it. Its conventions and five DoD gates are
kept and applied per milestone.
