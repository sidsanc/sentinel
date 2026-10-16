-- Reversal of 001_init.sql.
--
-- Down-migrations are not run automatically. Apply deliberately, by hand, following the
-- procedure in ROLLBACK.md -- including the DELETE from schema_migrations, without which
-- the up-migration will not re-apply.
--
-- Order matters: investigations references alerts, so it goes first. Triggers fall with
-- their tables; the shared function has to be dropped on its own.

drop table if exists investigations;
drop table if exists alerts;

-- Only safe because no other table uses it. Any future migration adopting this trigger
-- must remove this line from its own down-migration's assumptions.
drop function if exists set_updated_at();

-- schema_migrations is deliberately NOT dropped here. Removing the ledger of what has been
-- applied while rolling back one migration would lose the state of every other. Delete the
-- single row instead:
--   delete from schema_migrations where version = '001_init';
