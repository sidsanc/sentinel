-- Separate "the alert arrived" from "the alert was investigated".
--
-- Until now the existence of an alerts row meant both. So when a model call failed and the
-- caller retried (as the 503 + Retry-After told it to), the retry found the row, concluded
-- the alert was already handled, and returned 200 with no investigation. The model was never
-- asked. See tests/test_invariant_failed_delivery_is_retriable.py.
--
--   received       arrived, nobody is working on it (also: a model call failed; try again)
--   investigating  one request holds the claim and is calling the model right now
--   investigated   an investigation row exists; further deliveries are true duplicates
--
-- claimed_at is a lease. A worker that dies mid-call leaves the row 'investigating'; once
-- the lease expires another delivery may claim it, so a crash cannot strand an alert.

alter table alerts
    add column status text not null default 'received'
        check (status in ('received', 'investigating', 'investigated')),
    add column claimed_at timestamptz;

-- Backfill: anything that already has an investigation is finished. Alerts with none stay
-- 'received', which is correct -- they were stranded by exactly the bug being fixed and are
-- now retriable.
update alerts
set status = 'investigated'
where exists (select 1 from investigations i where i.run_id = alerts.run_id);

create index if not exists alerts_status_idx on alerts (status) where status <> 'investigated';
