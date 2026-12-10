"""The job criteria profile from a description (C8-35, ADR-0093): the v2 extraction, checked and
classified by rules the model can't overrule, then mapped into the job's skills and
requirements."""

from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from hirevion_core.ai.types import AiContext, ChatMessage, LlmResult, Tier
from hirevion_core.documents.jd import PROMPT_VERSION, extract_jd
from hirevion_core.jobs.jobs import RequirementInput, SkillInput, jd_changes

JD = (
    "Senior Backend Engineer (also: Platform Engineer)\n\n"
    "About us\nWe build payments software for banks.\n\n"
    "Responsibilities\n- Design and build REST APIs\n- Mentor junior engineers\n\n"
    "Requirements\n- Minimum 5 years of backend development\n"
    "- Must have strong Python and PostgreSQL\n"
    "- Bachelor's degree in Computer Science or a related field\n"
    "- AWS Certified Solutions Architect is mandatory\n"
    "- Must be authorised to work in India\n"
    "- Excellent communication skills\n\n"
    "Nice to have\n- Kafka\n- Kubernetes certification (CKA)\n- Willing to travel occasionally\n"
)
ANSWER: dict[str, Any] = {
    "title": "Senior Backend Engineer",
    "alternative_titles": [{"text": "Platform Engineer", "quote": "also: Platform Engineer"}],
    "industry": {"text": "Banking software", "quote": "payments software for banks"},
    "seniority": "senior",
    "seniority_quote": "Senior Backend Engineer",
    "employment_type": "full_time",
    "required_skills": [
        {"name": "Python", "quote": "strong Python"},
        {"name": "PostgreSQL", "quote": "PostgreSQL"},
        # Asked for under "Nice to have": preferred, whatever the model says.
        {"name": "Kafka", "quote": "Kafka"},
    ],
    "preferred_skills": [],
    "soft_skills": [
        {
            "name": "Communication",
            "quote": "Excellent communication skills",
            "importance": "must_have",
        }
    ],
    "experience_min": 5,
    "experience_max": None,
    "experience_quote": "Minimum 5 years of backend development",
    "responsibilities": [
        {"text": "Design and build REST APIs", "quote": "Design and build REST APIs"},
    ],
    "qualifications": [],
    "domain": [{"text": "Payments", "quote": "payments software"}],
    "education": [
        {
            "level": "bachelor",
            "fields": ["Computer Science"],
            "importance": "must_have",
            "quote": "Bachelor's degree in Computer Science",
        }
    ],
    "certifications": [
        {
            "name": "AWS Certified Solutions Architect",
            "importance": "must_have",
            "quote": "AWS Certified Solutions Architect is mandatory",
        },
        {
            "name": "Certified Kubernetes Administrator",
            "importance": "must_have",
            "quote": "Kubernetes certification (CKA)",
        },
        # Made up: not in the description.
        {"name": "Oracle DBA", "importance": "must_have", "quote": "Oracle DBA certification"},
    ],
    "eligibility": [
        {
            "kind": "work_authorization",
            "statement": "Authorised to work in India",
            "importance": "must_have",
            "quote": "Must be authorised to work in India",
        },
        {
            "kind": "travel",
            "statement": "Occasional travel",
            "importance": "must_have",
            "quote": "Willing to travel occasionally",
        },
    ],
    "location": None,
    "work_model": None,
}
# What v1 answered: every field v2 adds is optional.
V1_ANSWER: dict[str, Any] = {
    "title": "Senior Python Engineer",
    "required_skills": [{"name": "Python", "quote": "strong Python"}],
    "preferred_skills": [],
    "experience_min": 5,
    "experience_max": None,
    "responsibilities": [],
    "qualifications": [],
    "domain": [],
    "location": None,
    "work_model": None,
}


class FakeLLM:
    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer

    async def complete[T: BaseModel](
        self,
        ctx: AiContext,
        messages: Sequence[ChatMessage],
        schema: type[T],
        tier: Tier = "strong",
    ) -> LlmResult[T]:
        return LlmResult(schema.model_validate(self.answer), "fake-llm", 100, 100)


async def extract(answer: dict[str, Any], text: str = JD) -> Any:
    return await extract_jd(FakeLLM(answer), UUID(int=1), text, document_id=UUID(int=2))


async def test_the_v2_prompt_reads_the_whole_profile() -> None:
    assert PROMPT_VERSION == "jd-extract-v2"
    result = await extract(ANSWER)
    extraction = result.extraction
    assert [t.text for t in extraction.alternative_titles] == ["Platform Engineer"]
    assert extraction.industry is not None and extraction.industry.text == "Banking software"
    assert extraction.seniority == "senior"
    assert extraction.employment_type == "full_time"
    assert [s.name for s in extraction.soft_skills] == ["Communication"]
    assert [e.level for e in extraction.education] == ["bachelor"]


async def test_a_preferred_section_beats_the_model() -> None:
    extraction = (await extract(ANSWER)).extraction
    assert [s.name for s in extraction.required_skills] == ["Python", "PostgreSQL"]
    assert [s.name for s in extraction.preferred_skills] == ["Kafka"]
    cka = next(c for c in extraction.certifications if "Kubernetes" in c.name)
    assert (cka.importance, cka.mandatory) == ("preferred", False)
    travel = next(e for e in extraction.eligibility if e.kind == "travel")
    assert (travel.importance, travel.mandatory) == ("preferred", False)


async def test_only_explicit_wording_makes_a_gate() -> None:
    """Not every line of a description is mandatory: a must-have is a gate only when its line
    says so (must, mandatory, minimum, …)."""
    result = await extract(ANSWER)
    extraction = result.extraction
    gates = {s.name: s.mandatory for s in extraction.required_skills}
    assert gates == {"Python": True, "PostgreSQL": True}  # "Must have strong Python and …"
    assert extraction.soft_skills[0].mandatory is False  # "Excellent communication skills"
    assert extraction.education[0].mandatory is False  # a degree, without "must"
    aws = next(c for c in extraction.certifications if c.name.startswith("AWS"))
    assert (aws.importance, aws.mandatory) == ("must_have", True)
    authorisation = next(e for e in extraction.eligibility if e.kind == "work_authorization")
    assert authorisation.mandatory is True
    assert extraction.experience_mandatory is True  # "Minimum 5 years …"


async def test_items_without_their_quote_are_dropped_and_counted() -> None:
    result = await extract(ANSWER)
    assert [c.name for c in result.extraction.certifications] == [
        "AWS Certified Solutions Architect",
        "Certified Kubernetes Administrator",
    ]
    assert result.dropped == 1
    invented = {**ANSWER, "seniority": "principal", "seniority_quote": "Principal Architect"}
    assert (await extract(invented)).extraction.seniority is None


async def test_a_v1_answer_still_reads() -> None:
    extraction = (await extract(V1_ANSWER)).extraction
    assert [s.name for s in extraction.required_skills] == ["Python"]
    assert extraction.soft_skills == [] and extraction.certifications == []
    assert extraction.experience_mandatory is False


async def test_the_criteria_go_into_the_job() -> None:
    result = await extract(ANSWER)
    stored = result.extraction.model_dump(mode="json")
    changes = jd_changes(stored)

    assert not isinstance(changes.skills, type(None))
    skills = list(changes.skills)  # type: ignore[arg-type]
    assert [(s.name, s.importance, s.kind) for s in skills] == [
        ("Python", "required", "technical"),
        ("PostgreSQL", "required", "technical"),
        ("Kafka", "preferred", "technical"),
        ("Communication", "required", "soft"),
    ]
    python = skills[0]
    assert python == SkillInput(
        name="Python",
        importance="required",
        kind="technical",
        mandatory=True,
        quote="strong Python",
        origin="jd",
    )

    requirements = list(changes.requirements)  # type: ignore[arg-type]
    assert [(r.kind, r.mandatory) for r in requirements] == [
        ("experience", True),
        ("education", False),
        ("certification", True),
        ("certification", False),
        ("work_authorization", True),
        ("custom", False),
    ]
    assert requirements[0] == RequirementInput(
        kind="experience",
        statement="At least 5 years of experience",
        mandatory=True,
        quote="Minimum 5 years of backend development",
        origin="jd",
    )
    assert requirements[1].rule == {"level": "bachelor", "fields": ["Computer Science"]}
    assert requirements[2].rule == {"name": "AWS Certified Solutions Architect"}
    assert requirements[5].rule == {"topic": "travel"}
    assert changes.alternative_titles == ["Platform Engineer"]
    assert changes.seniority == "senior"
    assert changes.industry == "Banking software"
    assert changes.employment_type == "full_time"
    assert changes.experience_min == Decimal("5")
