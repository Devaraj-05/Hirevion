"""Request and response bodies of `/api/v1/portal/*` and `/api/v1/candidate-requests`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from hirevion_api.brand_schema import CandidateBrand
from hirevion_api.interviews.booking_schemas import CalendarLinksBody, PortalBookingState
from hirevion_api.interviews.schemas import InterviewLanguage
from hirevion_core.candidate_portal.requests import MESSAGE_MAX

RequestKind = Literal[
    "reschedule",
    "support",
    "accommodation",
    "alternative_process",
    "data_access",
    "data_correction",
    "data_erasure",
    "grievance",
    "nomination",
    "consent_withdrawal",
]
RequestStatus = Literal["open", "in_progress", "resolved", "declined"]


class PortalLinkRequest(BaseModel):
    token: str = Field(min_length=1, max_length=500)
    kind: Literal["invitation", "reset"]


class PortalLinkResponse(BaseModel):
    """What an emailed link still opens. The rest is there only while it does."""

    usable: bool
    email: str | None = None
    organization: str | None = None


class PortalAccount(BaseModel):
    id: UUID
    name: str
    email: str
    locale: str


class PortalOrganization(BaseModel):
    id: UUID
    name: str
    support_email: str = Field(description="Where the candidate writes for help (PRD §25).")
    brand: CandidateBrand


class PortalSessionResponse(BaseModel):
    """Who is signed in to the portal."""

    account: PortalAccount
    organization: PortalOrganization


class PortalInterviewItem(BaseModel):
    id: UUID
    reference: str = Field(description="IV-0042.")
    job_title: str
    status: str
    starts_at: datetime
    expires_at: datetime
    timezone: str = Field(description="The interview's IANA time zone.")
    duration_minutes: int
    language: InterviewLanguage = Field(description="The language it is held in (ADR-0161).")
    can_take: bool = Field(description="Its window is open and it can be started in the app now.")
    browser_link: str | None = Field(
        None,
        description="Where it can be taken in a browser on a Mac or Linux (ADR-0164); null: only "
        "in the app for Windows.",
    )
    third_eye: str
    recorded: str = Field(description="What the interview records, in words.")
    booking: PortalBookingState | None = Field(
        None,
        description="The candidate chooses the time themselves (ADR-0122). Until they have, the "
        "window is how long they may still choose, and it can't be started.",
    )
    calendar: CalendarLinksBody | None = Field(
        None, description="Links that add it to their calendar, once its time is known."
    )


class PortalInterviewList(BaseModel):
    now: datetime = Field(description="The server's clock, for countdowns.")
    interviews: list[PortalInterviewItem]


class PortalRequestCreate(BaseModel):
    kind: RequestKind
    message: str = Field("", max_length=MESSAGE_MAX)
    interview_id: UUID | None = None
    details: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Per kind: reschedule `preferred`; accommodation `kinds`; consent withdrawal "
            "`purposes`; nomination `nominee_name`, `nominee_email`, `relationship`; "
            "correction `field`."
        ),
    )


class PortalRequestItem(BaseModel):
    id: UUID
    reference: str = Field(description="RQ-1A2B3C4D.")
    kind: RequestKind
    status: RequestStatus
    message: str
    interview_id: UUID | None
    details: dict[str, Any]
    response: str | None
    created_at: datetime
    updated_at: datetime


class PolicyItem(BaseModel):
    key: str
    title: str
    body: str = Field(description="Markdown, without the title.")
    version: str = Field(description="The version's date, for example 2026-12-23.")


class PolicyVersionItem(BaseModel):
    version: str
    material: bool = Field(description="Whether it changed something candidates had agreed to.")
    changes: str


class PolicyResponse(PolicyItem):
    """One policy as one version said it, with every version there has been."""

    current: bool
    versions: list[PolicyVersionItem]


class ConsentAnswerItem(BaseModel):
    purpose: str
    group: str | None = Field(description="Null for an answer from before version 2026-12-23.")
    text: str | None = Field(description="What they read. Null where only its version was kept.")
    required: bool
    accepted: bool
    withdrawn: bool


class ConsentDeleted(BaseModel):
    purposes: list[str]
    recordings: int
    files: int
    pictures: int


class ConsentEffects(BaseModel):
    """What taking something back did."""

    deleted: ConsentDeleted | None = None
    asked: list[str] = Field(
        default_factory=list, description="What a person at the organisation has to delete."
    )
    request: UUID | None = Field(None, description="The request that asks them to.")
    not_deleted: Literal["legal-hold", "storage-unavailable"] | None = None


class ConsentRecord(BaseModel):
    """An interview's consent as it stands."""

    interview_id: UUID
    interview_reference: str
    job_title: str
    interview_status: str
    notice_version: str
    basis: Literal["per_purpose", "combined"] = Field(
        description="`combined`: one box for the whole notice, as asked before 2026-12-23."
    )
    locale: str
    asked_at: datetime
    withdrawn_at: datetime | None
    items: list[ConsentAnswerItem]
    policies: dict[str, str] = Field(description="The version of each policy they were shown.")
    changed_policies: list[str] = Field(
        description="Policies with a change since then that matters to what they agreed to."
    )
    can_withdraw: bool
    effects: ConsentEffects


class ConsentWithdraw(BaseModel):
    purposes: list[str] = Field(min_length=1, max_length=20)


class NoticesResponse(BaseModel):
    """PRD §83: what an interview may collect, and the six policies as they are now."""

    disclosures: list[str]
    policies: list[PolicyItem]


class DownloadRelease(BaseModel):
    arch: str
    version: str
    notes: str
    published_at: datetime | None


class DownloadsResponse(BaseModel):
    download_url: str = Field(description="The stable channel's download page; empty until set.")
    minimum_version: str
    releases: list[DownloadRelease]
    system_requirements: list[str]


class CandidateRequestItem(BaseModel):
    """A candidate's request, as recruiters see it."""

    id: UUID
    reference: str
    kind: RequestKind
    status: RequestStatus
    message: str
    details: dict[str, Any]
    response: str | None
    candidate_id: UUID
    candidate_name: str
    candidate_email: str | None
    interview_id: UUID | None
    interview_reference: str | None
    handled_by: UUID | None
    handled_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CandidateRequestUpdate(BaseModel):
    status: Literal["in_progress", "resolved", "declined"]
    response: str | None = Field(None, max_length=MESSAGE_MAX)
