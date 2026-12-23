"""Request and response bodies for jobs, job descriptions and skills."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hirevion_core.jobs.jobs import JobChanges, RequirementInput, SkillInput

JobStatus = Literal["draft", "open", "paused", "closed", "archived"]
WorkModel = Literal["onsite", "hybrid", "remote"]
EmploymentType = Literal["full_time", "part_time", "contract", "internship", "temporary"]
Importance = Literal["required", "preferred", "optional"]
# The job criteria profile (C8-35, ADR-0093).
SkillKind = Literal["technical", "soft"]
MinEvidence = Literal["any", "project", "professional"]
Origin = Literal["jd", "recruiter"]
RequirementKind = Literal[
    "education",
    "certification",
    "experience",
    "location",
    "work_authorization",
    "language",
    "relocation",
    "custom",
]
OnFail = Literal["not_eligible", "review", "flag"]
IfAbsent = Literal["review", "fail"]
Seniority = Literal[
    "intern", "junior", "mid", "senior", "lead", "principal", "manager", "executive"
]
DocumentStatus = Literal[
    "uploaded", "scanning", "extracting", "ocr", "parsing", "parsed", "quarantined", "failed"
]
# The largest salary the database holds (NUMERIC(14, 2)).
SALARY_MAX = 999_999_999_999.99

# Fields that always have a value: sending null for them is refused.
_NOT_NULL = frozenset(
    {
        "title",
        "employment_type",
        "description",
        "responsibilities",
        "qualifications",
        "domain",
        "skills",
    }
)


class SkillBody(BaseModel):
    """A skill. The criteria settings (C8-35) left out keep what the job's skill of the same name
    has, or take the defaults for a new one."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    importance: Importance = "required"
    min_years: float | None = Field(None, ge=0, le=60)
    kind: SkillKind | None = None
    weight: int | None = Field(None, ge=1, le=5, description="Within its category, 1 to 5.")
    mandatory: bool | None = Field(
        None, description="A gate: missing it makes a candidate ineligible."
    )
    min_evidence: MinEvidence | None = Field(
        None, description="The least evidence that counts: mentioned anywhere, a project, a job."
    )
    alternatives: list[Annotated[str, Field(min_length=1, max_length=100)]] | None = Field(
        None, max_length=10, description="Other skills a recruiter accepts in its place."
    )
    quote: str | None = Field(None, max_length=500)
    origin: Origin | None = None

    def input(self) -> SkillInput:
        return SkillInput(
            self.name,
            self.importance,
            None if self.min_years is None else Decimal(str(self.min_years)),
            kind=self.kind,
            weight=self.weight,
            mandatory=self.mandatory,
            min_evidence=self.min_evidence,
            alternatives=None if self.alternatives is None else tuple(self.alternatives),
            quote=self.quote,
            origin=self.origin,
        )


class RequirementBody(BaseModel):
    """A requirement beyond the skills (C8-35): its `rule` depends on its kind (education:
    `level`, `fields`; certification: `name`; location: `places`; work_authorization:
    `country`; language: `language`, `level`; custom: `topic`)."""

    model_config = ConfigDict(extra="forbid")

    kind: RequirementKind
    statement: str = Field(max_length=300)
    rule: dict[str, Any] = Field(default_factory=dict)
    mandatory: bool = False
    on_fail: OnFail = "not_eligible"
    if_absent: IfAbsent = "review"
    quote: str | None = Field(None, max_length=500)
    origin: Origin = "recruiter"

    def input(self) -> RequirementInput:
        return RequirementInput(
            kind=self.kind,
            statement=self.statement,
            rule=self.rule,
            mandatory=self.mandatory,
            on_fail=self.on_fail,
            if_absent=self.if_absent,
            quote=self.quote,
            origin=self.origin,
        )


class JobFields(BaseModel):
    """The editable fields of a job; on an update, only the fields sent change."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(None, max_length=200)
    department_id: UUID | None = None
    team_id: UUID | None = None
    location: str | None = Field(None, max_length=200)
    work_model: WorkModel | None = None
    employment_type: EmploymentType | None = None
    experience_min: float | None = Field(None, ge=0, le=60)
    experience_max: float | None = Field(None, ge=0, le=60)
    description: str | None = Field(None, max_length=50_000)
    responsibilities: list[str] | None = Field(None, max_length=50)
    qualifications: list[str] | None = Field(None, max_length=50)
    domain: list[str] | None = Field(None, max_length=50)
    salary_min: float | None = Field(None, ge=0, le=SALARY_MAX)
    salary_max: float | None = Field(None, ge=0, le=SALARY_MAX)
    salary_currency: str | None = Field(None, min_length=3, max_length=3)
    recruiter_id: UUID | None = None
    hiring_manager_id: UUID | None = None
    interview_template_id: UUID | None = None
    skills: list[SkillBody] | None = Field(None, max_length=100)

    @model_validator(mode="after")
    def _required_values(self) -> JobFields:
        for name in _NOT_NULL & self.model_fields_set:
            if getattr(self, name) is None:
                raise ValueError(f"{name} can't be null")
        return self

    def changes(self) -> JobChanges:
        values: dict[str, Any] = {}
        for name in self.model_fields_set & set(JobChanges.__dataclass_fields__):
            value = getattr(self, name)
            if name == "skills":
                value = [skill.input() for skill in value]
            elif isinstance(value, float):
                value = Decimal(str(value))
            values[name] = value
        return JobChanges(**values)


class JobCreate(JobFields):
    title: str = Field(max_length=200)


class JobStatusChange(BaseModel):
    status: JobStatus


class JdApply(JobFields):
    """The recruiter's reviewed fields from a parsed description."""

    document_id: UUID


class SkillResponse(BaseModel):
    name: str
    skill_id: UUID | None
    importance: Importance
    min_years: float | None
    kind: SkillKind
    weight: int
    mandatory: bool
    min_evidence: MinEvidence
    alternatives: list[str]
    quote: str | None
    origin: Origin


class RequirementResponse(BaseModel):
    kind: RequirementKind
    statement: str
    rule: dict[str, Any]
    mandatory: bool
    on_fail: OnFail
    if_absent: IfAbsent
    quote: str | None
    origin: Origin


class CriteriaBody(BaseModel):
    """A job's matching criteria (C8-35): the skills and requirements are replaced as sent; the
    other fields change only when sent."""

    model_config = ConfigDict(extra="forbid")

    skills: list[SkillBody] = Field(max_length=100)
    requirements: list[RequirementBody] = Field(max_length=50)
    alternative_titles: list[Annotated[str, Field(max_length=200)]] | None = Field(
        None, max_length=10
    )
    seniority: Seniority | None = None
    industry: str | None = Field(None, max_length=200)
    experience_min: float | None = Field(None, ge=0, le=60)
    experience_max: float | None = Field(None, ge=0, le=60)

    def changes(self) -> JobChanges:
        values: dict[str, Any] = {
            "skills": [skill.input() for skill in self.skills],
            "requirements": [requirement.input() for requirement in self.requirements],
        }
        for name in ("seniority", "industry"):
            if name in self.model_fields_set:
                values[name] = getattr(self, name)
        if "alternative_titles" in self.model_fields_set:
            values["alternative_titles"] = self.alternative_titles or []
        for name in ("experience_min", "experience_max"):
            if name in self.model_fields_set:
                value = getattr(self, name)
                values[name] = None if value is None else Decimal(str(value))
        return JobChanges(**values)


class JobCriteria(BaseModel):
    """What a job's candidates are matched on (C8-35, ADR-0093), at its current version."""

    version: int
    skills: list[SkillResponse]
    requirements: list[RequirementResponse]
    alternative_titles: list[str]
    seniority: Seniority | None
    industry: str | None
    experience_min: float | None
    experience_max: float | None


class DocumentResponse(BaseModel):
    id: UUID
    status: DocumentStatus
    filename: str | None
    content_type: str | None
    size: int
    error_code: str | None
    attempts: int
    created_at: datetime
    updated_at: datetime


class JdResponse(DocumentResponse):
    """The latest description of a job: what was read from it, for review."""

    text: str | None
    flags: dict[str, Any]
    extraction: dict[str, Any] | None


class JobBase(BaseModel):
    id: UUID
    number: int
    reference: str
    title: str
    status: JobStatus
    department_id: UUID | None
    department_name: str | None
    location: str | None
    work_model: WorkModel | None
    employment_type: EmploymentType
    recruiter_id: UUID | None
    recruiter_name: str | None
    created_at: datetime
    updated_at: datetime


class JobStanding(BaseModel):
    """Where a job stands (C8-23, C8-24): its pipeline, as the list and the job page show it."""

    resumes: int
    """Resumes uploaded to the job (a ZIP counts as the resumes in it)."""
    ranked: int
    """Applications with a screening result."""
    interviews: int
    """Interviews scheduled for the job, not counting cancelled ones."""
    completed: int
    """Interviews held (completed, being evaluated or evaluated)."""
    selected: int
    """Applications whose hiring status is selected."""
    description_status: DocumentStatus | None
    """How far the job's latest description has got, or null when it has none."""


class JobSummary(JobBase, JobStanding):
    """A job in the list, with where it stands."""


class JobResponse(JobBase, JobStanding):
    version: int
    team_id: UUID | None
    team_name: str | None
    experience_min: float | None
    experience_max: float | None
    description: str
    responsibilities: list[str]
    qualifications: list[str]
    domain: list[str]
    salary_min: float | None
    salary_max: float | None
    salary_currency: str | None
    hiring_manager_id: UUID | None
    hiring_manager_name: str | None
    interview_template_id: UUID | None
    interview_template_name: str | None
    skills: list[SkillResponse]
    requirements: list[RequirementResponse]
    alternative_titles: list[str]
    seniority: Seniority | None
    industry: str | None
    jd_document_id: UUID | None
    latest_document: DocumentResponse | None


class JobVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    reason: str
    created_by: UUID | None
    created_at: datetime
    snapshot: dict[str, Any]


class SkillSuggestion(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    category: str


class Choice(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class JobChoices(BaseModel):
    """What the job form picks from: live departments and teams, and active people."""

    departments: list[Choice]
    teams: list[Choice]
    people: list[Choice]
    interview_templates: list[Choice]


class MustHaveResponse(BaseModel):
    key: str
    kind: str
    label: str
    on_fail: Literal["not_eligible", "review"]
    failed: int | None
    """People whose resume doesn't meet it."""
    alone: int | None
    """Those of them who meet every other must-have that turns people away."""


class MustHavesResponse(BaseModel):
    limit: int
    """More must-haves than this get a warning."""
    checked: int | None
    """People checked against the must-haves as they are now."""
    turned_away: int | None
    warnings: list[Literal["too_many", "turns_most_away"]]
    items: list[MustHaveResponse]
