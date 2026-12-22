"""The provider-neutral records an adapter reads and writes (ADR-0064)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

JobState = Literal["open", "closed"]


@dataclass(frozen=True, slots=True)
class ExternalJob:
    external_id: str
    title: str
    location: str | None = None
    description: str | None = None
    state: JobState = "open"


@dataclass(frozen=True, slots=True)
class ExternalCandidate:
    """A candidate as one of their applications to a job brings them."""

    external_id: str
    application_external_id: str
    name: str
    email: str | None = None
    phone: str | None = None


@dataclass(frozen=True, slots=True)
class OutboundResult:
    """An interview's result for the ATS: the scores as the portal shows them (people's changes
    included) and where the hiring stands."""

    application_external_id: str
    candidate_external_id: str | None
    interview_id: UUID
    evaluation_id: UUID
    overall_score: float | None
    communication_score: float | None
    hiring_status: str
    completed_at: datetime | None
    skills: dict[str, float | None] = field(default_factory=dict)
    withheld_reason: str | None = None
    """Why `overall_score` is None though the interview was evaluated: too little of it was
    assessed (ADR-0107). An ATS must not read that as 0."""


class AdapterError(Exception):
    """The ATS refused or failed; the message is safe to show and to store (no secrets)."""


class AtsAdapter(Protocol):
    """What every provider implements. Calls go to the provider's documented API; nothing
    outside `integrations/adapters/` knows which provider it is."""

    provider: str

    async def jobs(self) -> list[ExternalJob]: ...

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]: ...

    async def push_result(self, result: OutboundResult) -> bool:
        """Writes the result back; False when this integration doesn't write back (nothing was
        sent, so the result is offered again on a later sync)."""
        ...

    async def aclose(self) -> None: ...
