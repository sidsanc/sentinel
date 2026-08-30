"""Every SQL statement in the system, named, in one file.

No ORM. The reason is not purity: it is that in M6 you will care a great deal about
exactly which statements run inside which transaction and what they lock. An ORM hides
that, and the bugs M6 exists to prevent live precisely there.

Each constant says what it guarantees, because that is the part you forget.
"""

# Inserts the alert, or does nothing if this run_id already arrived.
# ON CONFLICT is what makes alert delivery idempotent: the same alert delivered three
# times by a flaky webhook produces one incident, not three.
INSERT_ALERT = """
insert into alerts (run_id, source, service, severity, summary, raw)
values ($1, $2, $3, $4, $5, $6)
on conflict (run_id) do nothing
returning id, created_at
"""

# Used when INSERT_ALERT conflicted, to fetch the row that already existed.
SELECT_ALERT_BY_RUN_ID = """
select id, created_at, run_id, source, service, severity, summary
from alerts
where run_id = $1
"""

# One investigation attempt. Always written, including when the model call failed --
# a failed attempt that cost money must still appear in the ledger.
INSERT_INVESTIGATION = """
insert into investigations (
    run_id, model, hypothesis,
    prompt_tokens, completion_tokens, cost_microdollars, latency_ms
)
values ($1, $2, $3, $4, $5, $6, $7)
returning id, created_at
"""

SELECT_INVESTIGATIONS_BY_RUN_ID = """
select id, created_at, model, hypothesis,
       prompt_tokens, completion_tokens, cost_microdollars, latency_ms
from investigations
where run_id = $1
order by created_at asc
"""

# The M0 gate: total spend for one incident, in microdollars.
SELECT_RUN_COST = """
select coalesce(sum(cost_microdollars), 0) as total_microdollars
from investigations
where run_id = $1
"""

RECORD_MIGRATION = """
insert into schema_migrations (version) values ($1)
on conflict (version) do nothing
"""

SELECT_APPLIED_MIGRATIONS = "select version from schema_migrations"
