"""The resume parse v2 (C8-36, ADR-0094): what each job and project involved, checked against the
resume; each single field found, not found or ambiguous; and a warning for whatever was left out."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from hirevion_core.ai.types import AiContext, ChatMessage, LlmResult, Tier
from hirevion_core.documents.resume import PROMPT_VERSION, parse_resume
from hirevion_core.documents.sections import normalise
from hirevion_core.ids import uuid7

RESUME = normalise(
    "Ravi Kumar\nravi.kumar@example.test | Bengaluru (open to Pune)\n\n"
    "Summary\nBackend engineer building payment systems with Java and Spring Boot.\n\n"
    "Skills\nJava, Spring Boot, PostgreSQL, Kafka, Docker\n\n"
    "Experience\n"
    "Senior Software Engineer, Acme Payments (Mar 2021 - Present)\n"
    "- Developed Java REST APIs with Spring Boot for UPI payments\n"
    "- Reduced API latency by 40%\n"
    "Tech stack: Java, Spring Boot, PostgreSQL, Kafka\n"
    "Software Engineer, Globex (Jul 2018 - Feb 2021)\n"
    "- Built reporting services in Python\n\n"
    "Internships\n"
    "Software Intern, Initech (May 2017 - Jul 2017)\n"
    "- Wrote unit tests in JUnit\n\n"
    "Projects\n"
    "Expense Tracker (academic, 2017)\n"
    "- Built with React and Node.js\n\n"
    "Education\nB.E., Computer Science, VTU, 2014 - 2018\n"
)[0]


def position(**fields: Any) -> dict[str, Any]:
    return {
        "company": None,
        "title": None,
        "start": None,
        "end": None,
        "current": False,
        "employment_type": None,
        "location": None,
        "responsibilities": [],
        "achievements": [],
        "technologies": [],
        "technologies_quote": None,
        **fields,
    }


ANSWER: dict[str, Any] = {
    "name": {"value": "Ravi Kumar", "quote": "Ravi Kumar", "alternatives": []},
    "email": {"value": "ravi.kumar@example.test", "quote": "ravi.kumar@example.test"},
    "phone": None,
    "location": {"value": "Bengaluru", "quote": "Bengaluru", "alternatives": ["Pune"]},
    "summary": {
        "value": "Backend engineer building payment systems",
        "quote": "Backend engineer building payment systems",
    },
    "skills": [
        {"name": name, "years": None, "quote": "Java, Spring Boot, PostgreSQL, Kafka, Docker"}
        for name in ("Java", "Spring Boot", "PostgreSQL", "Kafka", "Docker")
    ],
    "total_experience_years": 6,
    "positions": [
        position(
            company="Acme Payments",
            title="Senior Software Engineer",
            start="2021-03",
            current=True,
            employment_type="full_time",
            quote="Senior Software Engineer, Acme Payments (Mar 2021 - Present)",
            responsibilities=[
                {
                    "text": "Developed Java REST APIs with Spring Boot",
                    "quote": "Developed Java REST APIs with Spring Boot for UPI payments",
                },
                # Made up: not in the resume.
                {"text": "Led a team of ten", "quote": "Led a team of ten engineers"},
            ],
            achievements=[
                {"text": "Reduced API latency by 40%", "quote": "Reduced API latency by 40%"}
            ],
            # Kubernetes is nowhere in this job's lines.
            technologies=["Java", "Spring Boot", "PostgreSQL", "Kafka", "Kubernetes"],
            technologies_quote="Tech stack: Java, Spring Boot, PostgreSQL, Kafka",
        ),
        position(
            company="Globex",
            title="Software Engineer",
            start="2018-07",
            end="2021-02",
            employment_type="full_time",
            quote="Software Engineer, Globex (Jul 2018 - Feb 2021)",
            responsibilities=[
                {
                    "text": "Built reporting services in Python",
                    "quote": "Built reporting services in Python",
                }
            ],
            technologies=["Python"],
        ),
        position(
            company="Initech",
            title="Software Intern",
            start="2017-05",
            end="2017-07",
            employment_type="internship",
            quote="Software Intern, Initech (May 2017 - Jul 2017)",
            responsibilities=[
                {"text": "Wrote unit tests in JUnit", "quote": "Wrote unit tests in JUnit"}
            ],
            technologies=["JUnit"],
        ),
    ],
    "education": [
        {
            "institution": "VTU",
            "degree": "B.E.",
            "field": "Computer Science",
            "start": "2014",
            "end": "2018",
            "level": "bachelor",
            "status": "completed",
            "quote": "B.E., Computer Science, VTU, 2014 - 2018",
        }
    ],
    "certifications": [],
    "projects": [
        {
            "name": "Expense Tracker",
            "description": "A personal expense tracker",
            "context": "academic",
            "role": None,
            "start": "2017",
            "end": "2017",
            "technologies": ["React", "Node.js"],
            "technologies_quote": "Built with React and Node.js",
            "quote": "Expense Tracker (academic, 2017)",
        }
    ],
    "achievements": [],
    "languages": [],
    "links": [],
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


async def parse(answer: dict[str, Any]) -> dict[str, Any]:
    result = await parse_resume(FakeLLM(answer), UUID(int=1), RESUME, [RESUME], document_id=uuid7())
    return result.profile


async def test_each_job_says_what_it_involved() -> None:
    assert PROMPT_VERSION == "resume-parse-v2"
    profile = await parse(ANSWER)
    acme, globex, initech = profile["positions"]
    assert acme["employment_type"] == "full_time"
    assert [r["text"] for r in acme["responsibilities"]] == [
        "Developed Java REST APIs with Spring Boot"
    ]
    assert acme["responsibilities"][0]["section"] == "experience"
    assert [a["text"] for a in acme["achievements"]] == ["Reduced API latency by 40%"]
    # A technology counts only when the job's own lines name it.
    assert acme["technologies"] == ["Java", "Spring Boot", "PostgreSQL", "Kafka"]
    assert globex["technologies"] == ["Python"]
    assert (initech["employment_type"], initech["section"]) == ("internship", "internships")


async def test_projects_and_education_say_more() -> None:
    profile = await parse(ANSWER)
    [project] = profile["projects"]
    assert (project["context"], project["technologies"]) == ("academic", ["React", "Node.js"])
    [degree] = profile["education"]
    assert (degree["level"], degree["status"]) == ("bachelor", "completed")


async def test_each_single_field_is_found_missing_or_ambiguous() -> None:
    profile = await parse(ANSWER)
    assert profile["field_status"] == {
        "name": "found",
        "email": "found",
        "phone": "not_found",
        "location": "ambiguous",
        "summary": "found",
    }
    assert profile["alternatives"] == {"location": ["Pune"]}
    # An alternative the resume doesn't say isn't kept.
    invented = {**ANSWER, "location": {**ANSWER["location"], "alternatives": ["Delhi"]}}
    other = await parse(invented)
    assert other["field_status"]["location"] == "found"


async def test_what_was_left_out_is_a_warning() -> None:
    profile = await parse(ANSWER)
    assert {
        "field": "positions[0].responsibilities",
        "reason": "quote-not-found",
        "detail": "Led a team of ten",
    } in profile["warnings"]
    assert {
        "field": "positions[0].technologies",
        "reason": "not-in-its-lines",
        "detail": "Kubernetes",
    } in profile["warnings"]


async def test_a_v1_answer_still_reads() -> None:
    v1 = {
        **ANSWER,
        "positions": [
            {
                "company": "Acme Payments",
                "title": "Senior Software Engineer",
                "start": "2021",
                "end": None,
                "current": True,
                "quote": "Senior Software Engineer, Acme Payments (Mar 2021 - Present)",
            }
        ],
        "projects": [],
        "name": {"value": "Ravi Kumar", "quote": "Ravi Kumar"},
    }
    profile = await parse(v1)
    [acme] = profile["positions"]
    assert (acme["technologies"], acme["responsibilities"]) == ([], [])
    assert profile["field_status"]["name"] == "found"
