"""The shapes of data moving through the system.

These are Pydantic models, which means they validate at the boundary. An alert with a
missing service name is rejected at the door with a clear 422, rather than becoming a
None that surfaces as a confusing error three layers deeper.

Read this file first when you want to know what the system actually handles.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, Field, TypeAdapter, model_validator


class Severity(StrEnum):
    critical = "critical"
    warning = "warning"
    info = "info"


# Fixed, arbitrary, and never to change: derived identities are uuid5 of this namespace, so
# changing it would give every already-stored alert a new identity and break deduplication.
_IDENTITY_NAMESPACE = UUID("5e7d1a50-0b7e-4f0a-9a4e-7a1c6f0d2b11")
_TIMESTAMP = TypeAdapter(datetime)


def derive_run_id(source: str, fingerprint: str, starts_at: datetime) -> UUID:
    """The incident identity of one firing of one alert.

    The same alert redelivered has the same (source, fingerprint, starts_at), so it maps to
    the same id. The same alert firing again later has a different starts_at, so it is a new
    incident. The instant is normalised to UTC so "04:00Z" and "21:00-07:00" are one firing.
    """
    instant = starts_at.astimezone(UTC) if starts_at.tzinfo else starts_at.replace(tzinfo=UTC)
    return uuid5(_IDENTITY_NAMESPACE, f"{source}\n{fingerprint}\n{instant.isoformat()}")


class AlertIn(BaseModel):
    """What a caller POSTs to /alerts.

    Identity is decided in this order:

      1. `run_id`, if the caller supplied one. Always wins.
      2. Otherwise `source` + `fingerprint` + `starts_at`, when both of the latter are
         given. This is what Alertmanager-style senders provide, and what makes a repeated
         notification of one firing collapse onto one incident without the sender
         cooperating.
      3. Otherwise a random id. With nothing to key on there is no safe way to deduplicate,
         and guessing (hashing the summary, say) would silently merge a recurrence into an
         old incident. So it is not deduplicated, deliberately.
    """

    run_id: UUID = Field(default_factory=uuid4)
    source: str = Field(min_length=1, max_length=64, examples=["prometheus"])
    service: str = Field(min_length=1, max_length=128, examples=["checkout"])
    severity: Severity = Severity.warning
    summary: str = Field(min_length=1, max_length=2000)
    fingerprint: str | None = Field(default=None, min_length=1, max_length=256)
    starts_at: datetime | None = None
    raw: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _derive_identity(cls, data: Any) -> Any:
        if not isinstance(data, dict) or data.get("run_id") is not None:
            return data
        source, fingerprint, starts_at = (
            data.get("source"),
            data.get("fingerprint"),
            data.get("starts_at"),
        )
        if not (isinstance(source, str) and isinstance(fingerprint, str) and starts_at):
            return data
        try:
            parsed = _TIMESTAMP.validate_python(starts_at)
        except ValueError:
            return data  # a malformed starts_at is reported by its own field validation
        return {**data, "run_id": derive_run_id(source, fingerprint, parsed)}


class LlmResult(BaseModel):
    """The normalised result of one model call.

    Normalised because providers disagree about field names, and because M8 will route
    across several of them. Everything downstream reads this shape, not a provider's.
    """

    model: str
    text: str
    prompt_tokens: int
    completion_tokens: int
    # None means the cost could not be determined. It is not 0: free and unknown are
    # different facts, and a budget summed over a column that conflates them undercounts.
    cost_microdollars: int | None
    # litellm: LiteLLM's price table. local: a model on this machine, free by fact.
    # unknown: we could not tell.
    cost_source: str = "litellm"
    latency_ms: int
    finish_reason: str | None = None
    # True when the fallback model answered. See llm._fallback_used for how it is decided.
    fallback_used: bool = False


class InvestigationOut(BaseModel):
    id: int
    created_at: datetime
    model: str
    hypothesis: str
    prompt_tokens: int
    completion_tokens: int
    cost_microdollars: int | None
    latency_ms: int
    cost_source: str = "litellm"
    outcome: str = "ok"  # ok | failed. A failed attempt is a row, not an absence.
    error: str | None = None
    finish_reason: str | None = None
    fallback_used: bool = False


class AlertOut(BaseModel):
    run_id: UUID
    service: str
    severity: Severity
    summary: str
    created_at: datetime
    deduplicated: bool = False
    # received | investigating | investigated. A duplicate that arrives while another
    # request is mid-call sees 'investigating' and an empty investigations list: the
    # honest answer is "being handled", not "done".
    status: str = "received"
    investigations: list[InvestigationOut] = Field(default_factory=list)
    total_cost_microdollars: int = 0
    # How many calls the total could not account for. When nonzero, the total is a floor.
    unknown_cost_calls: int = 0

    @property
    def total_cost_usd(self) -> float:
        """Convenience for humans. Storage stays integer; only display divides."""
        return self.total_cost_microdollars / 1_000_000
