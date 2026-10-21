-- Reversal of 003_honest_cost_and_attempts.sql.
--
-- Not applied automatically. Follow ROLLBACK.md, including:
--   delete from schema_migrations where version = '003_honest_cost_and_attempts';
--
-- LOSSY, and deliberately so rather than hiding it:
--   * failed-attempt rows are deleted. The pre-003 schema has no way to say "this one
--     failed", and leaving them would present failures as successes with empty answers.
--   * rows whose cost was unknown are set to 0, which is precisely the conflation 003
--     existed to remove. After this, "unknown" and "free" are the same number again.
-- Both are written down here so that nobody reverts this and trusts the totals.
--
-- The code from before 003 is required afterwards; the current code reads these columns.

drop index if exists investigations_outcome_idx;
alter table investigations drop constraint if exists investigations_failed_has_no_cost;

delete from investigations where outcome = 'failed';
update investigations set cost_microdollars = 0 where cost_microdollars is null;

alter table investigations
    alter column cost_microdollars set not null,
    drop column if exists finish_reason,
    drop column if exists error,
    drop column if exists outcome,
    drop column if exists cost_source;
