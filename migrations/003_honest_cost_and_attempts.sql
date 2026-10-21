-- Make the investigations ledger honest about what it does not know.
--
-- 1. Cost can be unknown. cost_microdollars was NOT NULL, and the code wrote 0 whenever it
--    could not tell what a call cost, so "unknown" and "free" were the same number. A model
--    with no price entry looked free, and every budget summed from this column undercounted.
--    NULL now means unknown; cost_source says where a known number came from.
--
--      litellm  LiteLLM's price table (an estimate of the bill, not the bill)
--      local    a model on this machine; free is a fact, not a gap
--      unknown  we could not tell
--
-- 2. Failed attempts get rows. queries.py has always said a failed attempt "must still
--    appear in the ledger", and the handler raised before writing one. outcome and error
--    make a failure a first-class record instead of an absence.
--
-- 3. finish_reason, because a reasoning model spends completion tokens thinking, so an
--    answer cut off by max_tokens looks like a hypothesis unless the reason is kept.

alter table investigations
    alter column cost_microdollars drop not null,
    add column cost_source text not null default 'litellm'
        check (cost_source in ('litellm', 'local', 'unknown')),
    add column outcome text not null default 'ok'
        check (outcome in ('ok', 'failed')),
    add column error text,
    add column finish_reason text;

-- Backfill. Every existing row was a success. Zero-cost rows from a local model were free
-- by fact, not by absence of data; everything else keeps the price-table default.
update investigations set cost_source = 'local' where model like 'ollama/%';

-- A failed row has no answer, so no cost can be claimed for it, and the ledger can say so.
alter table investigations
    add constraint investigations_failed_has_no_cost
        check (outcome = 'ok' or cost_microdollars is null);

create index if not exists investigations_outcome_idx on investigations (outcome)
    where outcome <> 'ok';
