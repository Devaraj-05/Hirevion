"""Request and response bodies of the careers pages (Q104; ADR-0151)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from hirevion_api.brand_schema import CandidateBrand
from hirevion_core.careers.consent import ApplyPurpose
from hirevion_core.careers.postings import Posting, PublicJob
from hirevion_core.careers.questions import Question, QuestionKind

CareersWorkModel = Literal["onsite", "hybrid", "remote"]
CareersEmploymentType = Literal["full_time", "part_time", "contract", "internship", "temporary"]


# For the organisation


class CareersSettings(BaseModel):
    slug: str = Field(description="The page's address: `/careers/<slug>` on the candidates' host.")
    enabled: bool
    intro: str
    privacy_url: str | None
    saved: bool = Field(description="False while nobody saved it; `slug` is then a suggestion.")
    url: str = Field(description="The page's whole address.")
    jobs_shown: int = Field(description="How many jobs anyone can see there now.")


class CareersSettingsBody(BaseModel):
    slug: str = Field(min_length=1, max_length=100)
    enabled: bool
    intro: str = Field(default="", max_length=8000)
    privacy_url: str | None = Field(default=None, max_length=1000)


class CareersQuestion(BaseModel):
    id: str = Field(min_length=1, max_length=24, pattern=r"^[a-z0-9]+$")
    kind: QuestionKind
    label: str = Field(max_length=1000)
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=50)

    def question(self) -> Question:
        return Question(self.id, self.kind, self.label, self.required, tuple(self.options))

    @classmethod
    def of(cls, question: Question) -> CareersQuestion:
        return cls(
            id=question.id,
            kind=question.kind,
            label=question.label,
            required=question.required,
            options=list(question.options),
        )


class JobPostingBody(BaseModel):
    published: bool
    closes_on: date | None = Field(
        default=None, description="The last day to apply, in the organisation's time zone."
    )
    show_salary: bool = False
    questions: list[CareersQuestion] = Field(default_factory=list, max_length=50)


class JobPostingResponse(BaseModel):
    job_id: UUID
    published: bool
    closes_on: date | None
    show_salary: bool
    questions: list[CareersQuestion]
    shown: bool = Field(
        description="Whether anyone can see the job now: the organisation's page and this switch "
        "are on, the job is open, and its last day hasn't passed."
    )
    url: str | None = Field(description="The job's own page; null while the careers page is off.")

    @classmethod
    def of(cls, posting: Posting, origin: str) -> JobPostingResponse:
        return cls(
            job_id=posting.job_id,
            published=posting.published,
            closes_on=posting.closes_on,
            show_salary=posting.show_salary,
            questions=[CareersQuestion.of(question) for question in posting.questions],
            shown=posting.shown,
            url=f"{origin}/careers/{posting.page_slug}/jobs/{posting.job_id}"
            if posting.page_slug
            else None,
        )


class SentAnswer(BaseModel):
    id: str
    kind: QuestionKind
    label: str
    answer: str | None


class SentFormResponse(BaseModel):
    """One time the person sent the form for the job."""

    id: UUID
    sent_at: datetime
    confirmed_at: datetime
    repeated: bool = Field(description="They had already applied for this job.")
    name: str
    email: str
    phone: str | None
    filename: str | None
    answers: list[SentAnswer]
    future_jobs: bool = Field(description="They agreed to be kept for later jobs too.")


# For anyone


class CareersOrganization(BaseModel):
    slug: str
    brand: CandidateBrand
    website: str | None
    country: str
    timezone: str
    intro: str
    privacy_url: str | None
    support_email: str


class CareersJobItem(BaseModel):
    id: UUID
    title: str
    location: str | None
    work_model: CareersWorkModel | None
    employment_type: CareersEmploymentType
    department: str | None
    posted_at: datetime
    closes_on: date | None

    @classmethod
    def of(cls, job: PublicJob) -> CareersJobItem:
        return cls.model_validate(job, from_attributes=True)


class CareersFilters(BaseModel):
    """What the page can be narrowed by: only what an open job has."""

    locations: list[str]
    departments: list[str]
    employment_types: list[CareersEmploymentType]
    work_models: list[CareersWorkModel]


class CareersPageResponse(BaseModel):
    organization: CareersOrganization
    total: int = Field(description="How many jobs match.")
    jobs: list[CareersJobItem]
    next_cursor: str | None
    filters: CareersFilters


class CareersSalary(BaseModel):
    minimum: float | None
    maximum: float | None
    currency: str


class CareersConsentAsk(BaseModel):
    purpose: ApplyPurpose
    required: bool
    text: str
    policies: list[str] = Field(description="The policies linked beside it (`/notices/<key>`).")


class CareersForm(BaseModel):
    """What the application form needs."""

    ticket: str = Field(description="Signed for this job and moment; sent back with the form.")
    work_bits: int = Field(
        description="Find a whole number `n` for which SHA-256 of `<ticket>:<n>` starts with this "
        "many zero bits, and send it as `solution`. Without one, fewer applications are taken."
    )
    questions: list[CareersQuestion]
    consents: list[CareersConsentAsk]


class CareersJobResponse(BaseModel):
    organization: CareersOrganization
    job: CareersJobItem
    is_open: bool
    description: str
    responsibilities: list[str]
    qualifications: list[str]
    experience_min: float | None
    experience_max: float | None
    salary: CareersSalary | None
    form: CareersForm | None = Field(description="Null once the job takes no applications.")


class CareersSitemapJob(BaseModel):
    id: UUID
    updated_at: datetime


class CareersSitemap(BaseModel):
    jobs: list[CareersSitemapJob]


class ApplicationSent(BaseModel):
    """The same for everyone, whether or not they applied before."""

    status: Literal["check-email"] = "check-email"


class ConfirmationResponse(BaseModel):
    state: Literal["waiting", "confirmed", "repeated"]
    job_title: str
    company: str
    email: str
    filename: str | None
    account_token: str | None = Field(
        default=None,
        description="Only in the answer to confirming, for someone without a password yet: opens "
        "`/invitation/<token>`.",
    )


# In the portal


class PortalApplicationItem(BaseModel):
    id: UUID
    job_title: str
    applied_at: datetime
    updated_at: datetime
    state: Literal["received", "in_review", "interview", "answered"]
    job_open: bool
