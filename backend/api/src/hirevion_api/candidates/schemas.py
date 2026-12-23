"""Response bodies for resumes, candidates and applications."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from hirevion_api.jobs.schemas import DocumentStatus
from hirevion_api.review.schemas import HiringStatus

Stage = Literal[
    "uploaded",
    "parsed",
    "screened",
    "ranked",
    "review",
    "shortlisted",
    "rejected",
    "on_hold",
    "interview",
    "interviewed",
]


class CandidateRef(BaseModel):
    id: UUID
    name: str


class ResumeDocumentResponse(BaseModel):
    """A resume or ZIP archive uploaded to a job, and how far the pipeline got with it."""

    id: UUID
    kind: Literal["resume", "archive"]
    status: DocumentStatus
    filename: str | None
    content_type: str | None
    size: int
    error_code: str | None
    attempts: int
    parent_id: UUID | None
    flags: dict[str, Any]
    can_open: bool = False
    """Whether the original file can be opened: stored, scanned and clean (C8-44)."""
    language: str | None = None
    """What the resume is written in, as "hi" or "de", when that can be told (ADR-0136)."""
    candidate: CandidateRef | None
    created_at: datetime
    updated_at: datetime


class ResumeSummary(BaseModel):
    """A job's resumes at a glance (C8-24)."""

    files: int
    """Resumes and ZIP archives: what the job's resume list pages through."""
    resumes: int
    ready: int
    """Read: each is a candidate of the job."""
    reading: int
    """Not read yet, or being read."""
    failed: int
    """Couldn't be read, or flagged as unsafe."""


class CandidateSummary(BaseModel):
    id: UUID
    name: str
    email: str | None
    location: str | None
    headline: str | None
    skills: list[str]
    """The first few skills, in the resume's order."""
    flags: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class ApplicationResponse(BaseModel):
    id: UUID
    stage: Stage
    document_id: UUID | None
    candidate: CandidateSummary
    created_at: datetime


class CandidateSkillResponse(BaseModel):
    name: str
    skill_id: UUID | None
    years: float | None


class CandidateApplication(BaseModel):
    id: UUID
    job_id: UUID
    job_reference: str
    job_title: str
    stage: Stage
    hiring_status: HiringStatus
    created_at: datetime


class CandidateSearchBody(BaseModel):
    """What to find. It travels in the body, not the address: addresses end up in logs, and what
    is typed here is often a person's name or phone number."""

    model_config = ConfigDict(extra="forbid")

    words: str = Field(
        "",
        max_length=200,
        description="Name, email, phone, skills or words of the resume. Every word has to be "
        "there; the start of a word is enough from three letters on.",
    )
    job_id: UUID | None = None
    round_id: UUID | None = None
    statuses: list[HiringStatus] = Field(default_factory=list, max_length=9)
    skills: list[str] = Field(default_factory=list, max_length=10)
    limit: int = Field(25, ge=1, le=100)
    cursor: str | None = Field(None, max_length=1024)


class FoundApplication(CandidateApplication):
    round_name: str | None


class ExcerptPiece(BaseModel):
    text: str
    hit: bool


class FoundCandidate(CandidateSummary):
    phone: str | None
    applications: list[FoundApplication]
    excerpt: list[ExcerptPiece] | None = Field(
        description="Where a resume has the words, for someone found by their resume alone."
    )


class CandidateSearchPage(BaseModel):
    items: list[FoundCandidate]
    next_cursor: str | None
    total: int = Field(description="How many match; counted up to 1,000.")
    more: bool = Field(description="There are more than `total`.")


class CandidateDocument(BaseModel):
    id: UUID
    filename: str | None
    content_type: str | None
    size: int
    status: DocumentStatus
    flags: dict[str, Any]
    created_at: datetime


class CandidateResponse(CandidateSummary):
    phone: str | None
    profile: dict[str, Any]
    """The parsed resume: every item carries its `quote`, `page` and `section`."""
    skill_details: list[CandidateSkillResponse]
    applications: list[CandidateApplication]
    documents: list[CandidateDocument]
