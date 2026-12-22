"""Response bodies for resumes, candidates and applications."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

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
    candidate: CandidateRef | None
    viewable: bool
    """Whether it can be opened and downloaded: its file was scanned and found clean."""
    created_at: datetime
    updated_at: datetime


class PreviewPage(BaseModel):
    number: int
    """From 1."""
    image: str
    """The page drawn as a JPEG, as a `data:` URL."""


class ResumePreview(BaseModel):
    """A resume to read (ADR-0106): pictures of its pages when it is a PDF or an image, and its
    text. Never the file itself."""

    document_id: UUID
    filename: str | None
    content_type: str | None
    candidate: CandidateRef | None
    page_count: int
    """How many pages can be shown; 0 for a format that is only text, or a file that couldn't be
    drawn."""
    pages: list[PreviewPage]
    next_page: int | None
    """The `page` to ask for to go on; null at the end."""
    text: str | None
    """The text as it was read: identity numbers masked, hidden instructions taken out."""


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
