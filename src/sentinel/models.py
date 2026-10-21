"""The shapes of data moving through the system.

These are Pydantic models, which means they validate at the boundary. An alert with a
missing service name is rejected at the door with a clear 422, rather than becoming a
None that surfaces as a confusing error three layers deeper.

Read this file first when you want to know what the system actually handles.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class Severity(StrEnum):
    critical = "critical"
    warning = "warning"
    info = "info"


class AlertIn(BaseModel):
    """What a caller POSTs to /alerts.

    run_id is optional: supply it to make delivery idempotent (send the same alert twice,
    get one incident), omit it and one is generated.
    """

    run_id: UUID = Field(default_factory=uuid4)
    source: str = Field(min_length=1, max_length=64, examples=["prometheus"])
    service: str = Field(min_length=1, max_length=128, examples=["checkout"])
    severity: Severity = Severity.warning
    summary: str = Field(min_length=1, max_length=2000)
    raw: dict[str, Any] = Field(default_factory=dict)


class LlmResult(BaseModel):
    """The normalised result of one model call.

    Normalised because providers disagree about field names, and because M8 will route
    across several of them. Everything downstream reads this shape, not a provider's.
    """

    model: str
    text: str
    prompt_tokens: int
    completion_tokens: int
    cost_microdollars: int
    latency_ms: int


class InvestigationOut(BaseModel):
    id: int
    created_at: datetime
    model: str
    hypothesis: str
    prompt_tokens: int
    completion_tokens: int
    cost_microdollars: int
    latency_ms: int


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

    @property
    def total_cost_usd(self) -> float:
        """Convenience for humans. Storage stays integer; only display divides."""
        return self.total_cost_microdollars / 1_000_000
