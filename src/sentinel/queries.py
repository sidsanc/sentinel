"""Every SQL statement in the system, named, in one file.

No ORM. The reason is not purity: it is that in M6 you will care a great deal about
exactly which statements run inside which transaction and what they lock. An ORM hides
that, and the bugs M6 exists to prevent live precisely there.

Each constant says what it guarantees, because that is the part you forget.
"""

# Inserts the alert, or does nothing if this run_id already arrived.
# ON CONFLICT is what makes alert delivery idempotent: the same alert delivered three
# times by a flaky webhook produces one incident, not three.
#
# A row that is inserted here is born 'investigating': the request that created it owns
# the claim and goes straight on to call the model.
INSERT_ALERT = """
insert into alerts (run_id, source, service, severity, summary, raw, status, claimed_at)
values ($1, $2, $3, $4, $5, $6, 'investigating', now())
on conflict (run_id) do nothing
returning id, created_at
"""

# Used when INSERT_ALERT conflicted, to fetch the row that already existed.
SELECT_ALERT_BY_RUN_ID = """
select id, created_at, run_id, source, service, severity, summary, status
from alerts
where run_id = $1
"""

# Take over an alert that arrived earlier but was never investigated -- because the model
# call failed and the caller is retrying, or because the worker holding it died.
#
# This single UPDATE is the mutual exclusion: Postgres serialises concurrent updates to one
# row, so of two simultaneous deliveries exactly one gets a row back and the other gets
# none. An 'investigating' row is only claimable once its lease ($2 seconds) has run out.
CLAIM_ALERT = """
update alerts
set status = 'investigating', claimed_at = now()
where run_id = $1
  and (
        status = 'received'
     or (status = 'investigating' and claimed_at < now() - make_interval(secs => $2))
  )
returning id, created_at
"""

# The model failed: hand the alert back so the retry the caller was told to make can work.
RELEASE_ALERT = """
update alerts
set status = 'received', claimed_at = null
where run_id = $1 and status = 'investigating'
"""

MARK_INVESTIGATED = """
update alerts
set status = 'investigated'
where run_id = $1
"""

# One investigation attempt, successful or not. A failed attempt gets a row too (outcome
# 'failed', with the error): the ledger must show it happened, and a gap would read as
# "nothing was tried". cost_microdollars is NULL when the cost is unknown -- never 0 as a
# stand-in, because free and unknown are different facts (see cost_source).
INSERT_INVESTIGATION = """
insert into investigations (
    run_id, model, hypothesis,
    prompt_tokens, completion_tokens, cost_microdollars, latency_ms,
    cost_source, outcome, error, finish_reason, fallback_used
)
values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
returning id, created_at
"""

SELECT_INVESTIGATIONS_BY_RUN_ID = """
select id, created_at, model, hypothesis,
       prompt_tokens, completion_tokens, cost_microdollars, latency_ms,
       cost_source, outcome, error, finish_reason, fallback_used
from investigations
where run_id = $1
order by created_at asc, id asc
"""

# The M0 gate: total spend for one incident, in microdollars -- plus how many calls the
# total could not account for. A sum that silently skips unknowns presents a floor as if it
# were the answer; the count lets a reader see how much of the total is missing.
SELECT_RUN_COST = """
select coalesce(sum(cost_microdollars), 0) as total_microdollars,
       count(*) filter (where cost_microdollars is null) as unknown_cost_calls
from investigations
where run_id = $1
"""
RECORD_MIGRATION = """
insert into schema_migrations (version) values ($1)
on conflict (version) do nothing
"""

SELECT_APPLIED_MIGRATIONS = "select version from schema_migrations"
