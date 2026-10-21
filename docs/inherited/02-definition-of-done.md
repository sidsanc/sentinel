# Definition of Done

Run this checklist before declaring any project complete. Every box, honestly.

The failure mode this prevents is specific: an agent (or a person at 1am) declaring a
feature complete without end-to-end verification. It is one of the two most-documented
long-running-agent failures — the other being over-commitment, attempting to one-shot the
whole thing and running out of context halfway.

---

## Gate 1 — It runs

- [ ] `git clone` into a fresh directory, `docker compose up`, and everything the
      project needs starts. No manual steps not in the README.
- [ ] `make test` passes. Zero failures, **zero skips**, zero `xfail`.
- [ ] `make lint` and `mypy --strict src/` pass.
- [ ] No `TODO`, `FIXME`, or `XXX` in non-test code.

## Gate 2 — It is correct

- [ ] Every invariant in `SPEC.md` has at least one `test_invariant_*` test.
- [ ] **Each invariant test has been verified by breaking the code once and watching it
      fail.** A test that passes whether or not the feature exists is not a test. Record
      in `BUILD_LOG.md` that you did this.
- [ ] Every failure-injection scenario in the spec has a passing test.
- [ ] Property tests exist wherever the spec describes stateful logic.
- [ ] Error paths have been executed at least once, not just written.

## Gate 3 — It is measured

- [ ] `make bench` runs from a clean database and produces `bench/results.json`.
- [ ] The number is in the README, with the command that reproduces it.
- [ ] The number includes its conditions: model name, date, dataset size, `n`.
- [ ] Where the spec asks for a comparison (before/after, config A vs B), both sides are
      reported — including when the result is unflattering.

## Gate 4 — Someone else can use it

- [ ] README states the problem in three sentences, in the words of someone who has hit
      it.
- [ ] A minimal working example that can be copy-pasted.
- [ ] An architecture diagram, inline Mermaid.
- [ ] Known limitations stated plainly. Every project has them; a README without a
      limitations section is not finished, it is marketing.
- [ ] `.env.example` lists every required variable.

## Gate 5 — It is recorded

- [ ] `BUILD_LOG.md` has an entry per session, each leading with what broke.
- [ ] `OPEN_QUESTIONS.md` items are resolved or explicitly deferred with a reason.
- [ ] The `CLAUDE.md` checklist in the repo is up to date.

---

## Never mark done when

- A test is skipped, disabled, commented out, or marked `xfail`.
- The number is missing, or was measured by hand rather than by `make bench`.
- An invariant is implemented but untested.
- "It works on my machine" is doing load-bearing work.
- You have not actually run the clean-clone path.

## The honest-report rule

If a gate fails, say so plainly and say which. Do not round up to done, and do not bury a
failing gate in a paragraph of what went well. A project reported as 80% done with the
gaps named is more useful than one reported as complete that isn't.
