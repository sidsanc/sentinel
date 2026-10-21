# Inherited conventions

Copies of two documents this repo's rules depend on. They originally lived in
`../agentic-program/docs/`, which is not part of this repository: a clean clone of
Sentinel could not load them.

| File | For |
|---|---|
| [01-conventions.md](01-conventions.md) | Language, tooling, SQL, errors, tests |
| [02-definition-of-done.md](02-definition-of-done.md) | The five gates every milestone must pass |

They are copies, not the source of truth for `agentic-program/`. If that project changes
them, bring the change here as a deliberate commit and note it in `DECISIONS.md`. Do not
edit these files to describe Sentinel-specific deviations — those go in
`OPEN_QUESTIONS.md`.
