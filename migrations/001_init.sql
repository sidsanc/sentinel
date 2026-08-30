-- M0 schema.
--
-- Two tables. `alerts` is what came in. `investigations` is what the system did about it.
-- They are separate because one alert may later produce many investigation attempts
-- (M3 onward), and because an alert must survive even if every investigation fails.

create table if not exists schema_migrations (
    version    text primary key,
    applied_at timestamptz not null default now()
);

-- Keeps `updated_at` honest without the application having to remember to set it.
create or replace function set_updated_at() returns trigger as $$
begin
    new.updated_at = now();
    return new;
end;
$$ language plpgsql;

create table if not exists alerts (
    id         bigserial   primary key,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    -- The idempotency handle for the whole incident. Supplied by the caller, not
    -- generated here, so a retried delivery of the same alert collapses onto one row
    -- instead of creating a duplicate incident. This is why it is UNIQUE.
    run_id     uuid        not null unique,
    source     text        not null,
    service    text        not null,
    severity   text        not null,
    summary    text        not null,
    -- The original payload, untouched. When your parsing turns out to be wrong in M3,
    -- this is what lets you re-run against what actually arrived.
    raw        jsonb       not null
);

create trigger alerts_set_updated_at
    before update on alerts
    for each row execute function set_updated_at();

create table if not exists investigations (
    id                bigserial   primary key,
    created_at        timestamptz not null default now(),
    updated_at        timestamptz not null default now(),
    run_id            uuid        not null references alerts (run_id) on delete cascade,
    model             text        not null,
    hypothesis        text        not null,
    prompt_tokens     bigint      not null,
    completion_tokens bigint      not null,
    -- Money is an integer, never a float. Microdollars: 1_000_000 = $1.00.
    -- Floats silently lose cents once you are summing thousands of runs.
    cost_microdollars bigint      not null,
    latency_ms        bigint      not null
);

create trigger investigations_set_updated_at
    before update on investigations
    for each row execute function set_updated_at();

create index if not exists investigations_run_id_idx on investigations (run_id);
create index if not exists alerts_created_at_idx on alerts (created_at desc);
