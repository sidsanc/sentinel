-- Record which investigations were answered by the fallback model.
--
-- A dead primary is invisible from outside: the fallback absorbs it and the request still
-- returns 200. The only signal was the `model` field, which is ambiguous (the primary's
-- response omits the provider prefix the request carried, so requested and answered always
-- differ). An explicit column turns "is the primary healthy?" into a query:
--
--   select avg(fallback_used::int) from investigations
--   where outcome = 'ok' and created_at > now() - interval '1 hour';
--
-- Failed attempts are false: no model answered, so there is no fallback to speak of.

alter table investigations
    add column fallback_used boolean not null default false;

-- Backfill by the one signal that was ever reliable: a locally served model. Every local
-- answer so far came from the fallback, because the primary has always been a hosted model.
-- This is a heuristic about history, not a measurement, and is only correct for as long as
-- that remains true of the rows that exist today.
update investigations set fallback_used = true where model like 'ollama/%';
