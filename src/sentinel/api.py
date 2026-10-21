"""The HTTP surface, and the M0 pipeline.

One route matters: POST /alerts. Follow it top to bottom and you have seen the entire
system as it exists today.

    HTTP request
      -> Pydantic validates the body            (models.AlertIn)
      -> write the alert, or claim a stranded one (queries.INSERT_ALERT / CLAIM_ALERT)
      -> ask a model for a hypothesis           (llm.complete)
      -> write the attempt and mark it done     (queries.INSERT_INVESTIGATION, one transaction)
      -> read the total cost back               (queries.SELECT_RUN_COST)
      -> HTTP response

An alert has three states, because "it arrived" and "it was investigated" are different
facts and conflating them made a retry silently do nothing:

    received -> investigating -> investigated
        ^             |
        +-------------+   (the model call failed: hand it back so the retry can work)

Every one of those steps becomes a node in the LangGraph state machine at M3. The shape
is deliberately the same now, so that migration is a move rather than a rewrite -- with
one honest caveat: this route answers synchronously with the hypothesis, and a durable
incident workflow (M6) cannot. The response contract will change to "accepted" then.
"""

import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import structlog
from fastapi import FastAPI, HTTPException
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from sentinel import db, queries
from sentinel.config import get_settings
from sentinel.errors import RetriableError, TerminalError
from sentinel.llm import complete
from sentinel.models import AlertIn, AlertOut, InvestigationOut
from sentinel.telemetry import get_logger, get_tracer, setup_telemetry

# Bump this whenever SYSTEM_PROMPT changes. It rides along on every span so a change in
# measured quality can be attributed to the prompt or the model, never guessed at.
PROMPT_VERSION = "m0-triage-v1"

# M0's "intelligence". It is intentionally thin: the point of this milestone is the
# plumbing, and a weak prompt makes that honest rather than hiding it behind a good one.
SYSTEM_PROMPT = (
    "You are an SRE assistant. Given one alert, reply with at most three sentences "
    "naming the single most likely cause. You have no access to telemetry yet, so say "
    "plainly what you would need to look at. Do not invent specifics."
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup and shutdown. The pool opens once here, not per request."""
    setup_telemetry()
    await db.connect()
    get_logger().info("sentinel.started")
    yield
    await db.disconnect()


app = FastAPI(title="Sentinel", version="0.1.0", lifespan=lifespan)
FastAPIInstrumentor.instrument_app(app)


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness. `make up` waits on this before claiming success."""
    async with db.acquire() as conn:
        await conn.execute("select 1")
    return {"status": "ok"}


@app.post("/alerts", response_model=AlertOut)
async def receive_alert(alert: AlertIn) -> AlertOut:
    run_id = str(alert.run_id)
    settings = get_settings()
    # bind() attaches run_id to every subsequent log line in this request, so you can
    # grep one incident out of a busy log without threading the id through by hand.
    structlog.contextvars.bind_contextvars(run_id=run_id)
    log = get_logger()

    with get_tracer().start_as_current_span("alert.handle") as span:
        span.set_attribute("sentinel.run_id", run_id)
        span.set_attribute("sentinel.service", alert.service)
        span.set_attribute("sentinel.severity", str(alert.severity))

        # The handler is three short database phases around one long model call, and no
        # connection is held across the call. A model call takes seconds to tens of seconds
        # and the pool has ten connections: holding one per in-flight alert would make the
        # database pool, not the model, the concurrency limit. See
        # tests/test_invariant_no_connection_held_during_model_call.py.

        # -- phase 1: persist the alert, or take over a stranded one -------------------
        claim = await _claim(alert)
        span.set_attribute("sentinel.deduplicated", not claim.owned)
        span.set_attribute("sentinel.reclaimed", claim.reclaimed)

        if not claim.owned:
            # Finished, or another request is mid-call right now. Either way there is
            # nothing for this delivery to do, and calling the model again would pay twice
            # for one incident.
            log.info("alert.deduplicated", status=claim.status)
        else:
            log.info("alert.reclaimed" if claim.reclaimed else "alert.stored")

            # -- phase 2: ask a model (no connection held) -----------------------------
            call_started = time.perf_counter()
            try:
                result = await complete(
                    f"Alert from {alert.source} on service '{alert.service}' "
                    f"(severity {alert.severity}): {alert.summary}",
                    run_id=run_id,
                    system=SYSTEM_PROMPT,
                    prompt_version=PROMPT_VERSION,
                )
            except Exception as exc:
                # Whatever went wrong, write the attempt down and give the claim back.
                # The record: a failed call is part of the ledger, not an absence from it.
                # The release: otherwise the alert sits 'investigating' until the lease runs
                # out and the retry the caller is about to make is turned away. One
                # transaction, so a crash cannot leave the row recorded but still held.
                async with db.acquire() as conn, conn.transaction():
                    await conn.fetchrow(
                        queries.INSERT_INVESTIGATION,
                        alert.run_id,
                        settings.primary_model,
                        "",  # no answer
                        0,
                        0,
                        None,  # a failed call's cost is unknown, not zero
                        int((time.perf_counter() - call_started) * 1000),
                        "unknown",
                        "failed",
                        str(exc)[:1000],
                        None,
                        False,  # nothing answered, so nothing fell back
                    )
                    await conn.execute(queries.RELEASE_ALERT, alert.run_id)
                if isinstance(exc, TerminalError):
                    raise HTTPException(status_code=502, detail=str(exc)) from exc
                if isinstance(exc, RetriableError):
                    # 503 + Retry-After is the honest status: try again later.
                    raise HTTPException(
                        status_code=503, detail=str(exc), headers={"Retry-After": "5"}
                    ) from exc
                raise

            # -- phase 3: record the attempt and its cost, and mark the alert done -----
            # One transaction: an investigation row without the status flip would let the
            # next delivery pay for the same alert again.
            async with db.acquire() as conn, conn.transaction():
                await conn.fetchrow(
                    queries.INSERT_INVESTIGATION,
                    alert.run_id,
                    result.model,
                    result.text,
                    result.prompt_tokens,
                    result.completion_tokens,
                    result.cost_microdollars,
                    result.latency_ms,
                    result.cost_source,
                    "ok",
                    None,
                    result.finish_reason,
                    result.fallback_used,
                )
                await conn.execute(queries.MARK_INVESTIGATED, alert.run_id)
            claim.status = "investigated"

        # -- read back what this incident has cost so far ------------------------------
        async with db.acquire() as conn:
            investigations = await conn.fetch(queries.SELECT_INVESTIGATIONS_BY_RUN_ID, alert.run_id)
            cost_row = await conn.fetchrow(queries.SELECT_RUN_COST, alert.run_id)

        total = int(cost_row["total_microdollars"]) if cost_row else 0
        unknown = int(cost_row["unknown_cost_calls"]) if cost_row else 0
        span.set_attribute("sentinel.total_cost_microdollars", total)
        span.set_attribute("sentinel.unknown_cost_calls", unknown)

        return AlertOut(
            run_id=alert.run_id,
            service=alert.service,
            severity=alert.severity,
            summary=alert.summary,
            created_at=claim.created_at,
            deduplicated=not claim.owned,
            status=claim.status,
            investigations=[InvestigationOut(**dict(r)) for r in investigations],
            total_cost_microdollars=total,
            unknown_cost_calls=unknown,
        )


@dataclass
class _Claim:
    """The outcome of phase 1: did this request win the right to investigate?"""

    owned: bool  # True: this request must now call the model
    reclaimed: bool  # True: the alert pre-existed and was taken over, not newly inserted
    created_at: datetime
    status: str


async def _claim(alert: AlertIn) -> _Claim:
    settings = get_settings()
    async with db.acquire() as conn:
        row = await conn.fetchrow(
            queries.INSERT_ALERT,
            alert.run_id,
            alert.source,
            alert.service,
            str(alert.severity),
            alert.summary,
            json.dumps(alert.raw),
        )
        if row is not None:
            return _Claim(owned=True, reclaimed=False, created_at=row["created_at"], status="")

        # ON CONFLICT DO NOTHING fired: this run_id has arrived before. That alone does not
        # make it a duplicate. If it was never investigated -- the model failed and the
        # caller is retrying, or the worker died -- try to claim it.
        row = await conn.fetchrow(queries.CLAIM_ALERT, alert.run_id, settings.claim_lease_s)
        if row is not None:
            return _Claim(owned=True, reclaimed=True, created_at=row["created_at"], status="")

        existing = await conn.fetchrow(queries.SELECT_ALERT_BY_RUN_ID, alert.run_id)
        if existing is None:
            raise HTTPException(status_code=500, detail="alert vanished mid-request")
        return _Claim(
            owned=False,
            reclaimed=False,
            created_at=existing["created_at"],
            status=existing["status"],
        )


@app.get("/alerts/{run_id}", response_model=list[InvestigationOut])
async def get_investigations(run_id: UUID) -> list[InvestigationOut]:
    async with db.acquire() as conn:
        rows = await conn.fetch(queries.SELECT_INVESTIGATIONS_BY_RUN_ID, run_id)
    if not rows:
        raise HTTPException(status_code=404, detail=f"no investigations for run_id {run_id}")
    return [InvestigationOut(**dict(r)) for r in rows]
