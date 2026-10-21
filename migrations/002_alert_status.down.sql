-- Reversal of 002_alert_status.sql.
--
-- Not applied automatically. Follow ROLLBACK.md, including:
--   delete from schema_migrations where version = '002_alert_status';
--
-- Lossy by nature: the status column is dropped, so which alerts were stranded is forgotten.
-- After this, the application code from before 002 is required -- the current code reads
-- and writes these columns and will fail without them.

drop index if exists alerts_status_idx;
alter table alerts
    drop column if exists claimed_at,
    drop column if exists status;
