-- Reversal of 004_fallback_used.sql.
--
-- Not applied automatically. Follow ROLLBACK.md, including:
--   delete from schema_migrations where version = '004_fallback_used';
--
-- Lossy: which answers came from the fallback is forgotten, and with it the only queryable
-- record that the primary was ever down. The code from before 004 is required afterwards.

alter table investigations drop column if exists fallback_used;
