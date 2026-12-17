"""Labelled screening scenarios (C8-41, ADR-0099): four made-up jobs with their true criteria,
and for each job twelve families of candidates whose truth is known by construction:

- the level each job skill is shown at (work, internship, project, only listed, or not at all);
- whether each of the job's responsibilities is shown, partly shown or absent;
- the eligibility a careful recruiter would reach (pass, needs review, fail);
- a relevance grade, from 0 (irrelevant) to 3 (a strong fit).

Each candidate is the parse a perfect reader would make of the resume written with it, so the
screening is measured apart from parsing (`hv eval-resumes` measures that). Four variants per
family: 0 and 1 are the dev split, 2 and 3 the test split; settings are tuned on dev only.
Everyone is made up (Faker en-IN; emails on example.test).
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from faker import Faker

AS_OF = date(2026, 12, 15)
"""The day every scenario resume counts as uploaded: months run to it."""
VARIANTS = 4
SPLITS = {0: "dev", 1: "dev", 2: "test", 3: "test"}
MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
COMPANY_SUFFIXES = ("Technologies", "Software", "Systems", "Labs", "Analytics", "Solutions")

# The families, each with its grade and the eligibility a careful recruiter would reach.
GRADES: dict[str, int] = {
    "strong": 3,
    "aliases": 3,
    "gap": 3,
    "good": 2,
    "related": 2,
    "overlap": 2,
    "ambiguous": 2,
    "partial": 1,
    "missing_gate": 1,
    "stuffed": 1,
    "projects": 1,
    "irrelevant": 0,
}
FAMILIES = tuple(GRADES)
ELIGIBILITY: dict[str, str] = {
    "strong": "pass",
    "aliases": "pass",
    "gap": "pass",
    "good": "pass",
    "related": "pass",
    "overlap": "pass",
    "partial": "pass",
    "ambiguous": "needs_review",  # no place, no degree, a job without dates
    "stuffed": "needs_review",  # the gate only listed, never shown at work
    "projects": "needs_review",  # the gate shown in projects only, and no work
    "missing_gate": "fail",
    "irrelevant": "fail",
}
# The category the match itself calls for, apart from eligibility: a candidate without the gate
# skill is a partial match, however well they show the rest.
CATEGORY: dict[str, str] = {
    "strong": "strong",
    "aliases": "strong",
    "gap": "strong",
    "good": "good",
    "related": "good",
    "overlap": "good",
    "ambiguous": "good",
    "partial": "partial",
    "missing_gate": "partial",
    "projects": "partial",
    "stuffed": "limited",
    "irrelevant": "limited",
}
GENERIC_DUTIES = ("Worked on various client projects", "Attended daily stand-ups and reviews")
STUFFING = ("Java", "C#", "MongoDB", "Swift", "Rust", "Scala")


@dataclass(frozen=True)
class SkillSpec:
    name: str
    importance: str = "required"
    mandatory: bool = False
    """A gate: a candidate without it isn't eligible."""
    min_evidence: str = "any"
    weight: int = 1


@dataclass(frozen=True)
class RequirementSpec:
    kind: str
    statement: str
    rule: Mapping[str, Any] = field(default_factory=dict)
    on_fail: str = "review"
    if_absent: str = "review"


@dataclass(frozen=True)
class Duty:
    asked: str
    """The job's responsibility."""
    done: str
    """The line a resume that shows it writes."""
    skills: tuple[str, ...] = ()
    """The job skills `done` names, as the job spells them."""


@dataclass(frozen=True)
class JobSpec:
    key: str
    title: str
    role: str
    """What a candidate who does the work is called."""
    experience_min: int
    skills: tuple[SkillSpec, ...]
    duties: tuple[Duty, ...]
    requirements: tuple[RequirementSpec, ...]
    aliases: Mapping[str, str]
    """Another spelling the taxonomy knows, for some job skills."""
    related: tuple[str, str]
    """A must-have, and a related skill a candidate used instead."""
    instead_of_gate: str
    """What a candidate without the gate skill used instead."""
    implies_gate: tuple[str, ...] = ()
    """Job skills that imply the gate: a candidate without the gate has none of them either."""

    @property
    def gate(self) -> str:
        return next(skill.name for skill in self.skills if skill.mandatory)

    @property
    def required(self) -> list[str]:
        return [skill.name for skill in self.skills if skill.importance == "required"]

    @property
    def preferred(self) -> list[str]:
        return [skill.name for skill in self.skills if skill.importance == "preferred"]


EXPERIENCE = "At least {years} years of professional experience"
JOBS: tuple[JobSpec, ...] = (
    JobSpec(
        key="backend",
        title="Backend Engineer (Python)",
        role="Backend Engineer",
        experience_min=3,
        skills=(
            SkillSpec("Python", mandatory=True, min_evidence="professional", weight=3),
            SkillSpec("PostgreSQL", weight=2),
            SkillSpec("Docker"),
            SkillSpec("REST"),
            SkillSpec("Apache Kafka", "preferred"),
            SkillSpec("Redis", "preferred"),
        ),
        duties=(
            Duty(
                "Design and build REST APIs for payments",
                "Designed and built REST APIs for payments in Python",
                ("REST", "Python"),
            ),
            Duty(
                "Run services in Docker containers",
                "Ran services in Docker containers",
                ("Docker",),
            ),
            Duty(
                "Tune PostgreSQL queries for performance",
                "Tuned PostgreSQL queries for performance",
                ("PostgreSQL",),
            ),
        ),
        requirements=(
            RequirementSpec("experience", EXPERIENCE.format(years=3)),
            RequirementSpec(
                "location",
                "Based in Bengaluru, or willing to relocate",
                {"places": ["Bengaluru"]},
            ),
        ),
        aliases={"PostgreSQL": "Postgres", "REST": "RESTful"},
        related=("Docker", "Podman"),
        instead_of_gate="Ruby",
    ),
    JobSpec(
        key="frontend",
        title="Frontend Engineer (React)",
        role="Frontend Developer",
        experience_min=2,
        skills=(
            SkillSpec("React", mandatory=True, min_evidence="professional", weight=3),
            SkillSpec("TypeScript", weight=2),
            SkillSpec("CSS"),
            SkillSpec("Next.js", "preferred"),
            SkillSpec("Jest", "preferred"),
        ),
        duties=(
            Duty(
                "Build responsive React user interfaces",
                "Built responsive React user interfaces",
                ("React",),
            ),
            Duty("Write unit tests with Jest", "Wrote unit tests with Jest", ("Jest",)),
            Duty(
                "Improve web performance and accessibility",
                "Improved web performance and accessibility with modern CSS",
                ("CSS",),
            ),
        ),
        requirements=(
            RequirementSpec(
                "education",
                "A bachelor's degree in Computer Science",
                {"level": "bachelor", "fields": ["Computer Science"]},
            ),
        ),
        aliases={"React": "ReactJS", "CSS": "CSS3"},
        related=("TypeScript", "Angular"),
        instead_of_gate="Vue.js",
        implies_gate=("Next.js",),
    ),
    JobSpec(
        key="data",
        title="Data Engineer",
        role="Data Engineer",
        experience_min=3,
        skills=(
            SkillSpec("SQL", mandatory=True, min_evidence="professional", weight=3),
            SkillSpec("Python", weight=2),
            SkillSpec("Apache Spark"),
            SkillSpec("Apache Airflow"),
            SkillSpec("dbt", "preferred"),
        ),
        duties=(
            Duty(
                "Build batch data pipelines with Apache Spark",
                "Built batch data pipelines with Apache Spark and Python",
                ("Apache Spark", "Python"),
            ),
            Duty(
                "Schedule workflows in Apache Airflow",
                "Scheduled workflows in Apache Airflow",
                ("Apache Airflow",),
            ),
            Duty(
                "Model data in the warehouse with SQL",
                "Built data models in the warehouse with SQL",
                ("SQL",),
            ),
        ),
        requirements=(RequirementSpec("experience", EXPERIENCE.format(years=3)),),
        aliases={"Apache Spark": "PySpark"},
        related=("Apache Spark", "Apache Hadoop"),
        instead_of_gate="Pandas",
    ),
    JobSpec(
        key="devops",
        title="DevOps Engineer",
        role="DevOps Engineer",
        experience_min=4,
        skills=(
            SkillSpec("Kubernetes", mandatory=True, min_evidence="professional", weight=3),
            SkillSpec("Terraform", weight=2),
            SkillSpec("Amazon Web Services"),
            SkillSpec("Linux"),
            SkillSpec("Jenkins", "preferred"),
        ),
        duties=(
            Duty(
                "Run production Kubernetes clusters",
                "Ran production Kubernetes clusters on Amazon Web Services",
                ("Kubernetes", "Amazon Web Services"),
            ),
            Duty(
                "Manage infrastructure as code with Terraform",
                "Managed infrastructure as code with Terraform",
                ("Terraform",),
            ),
            Duty("Build CI/CD pipelines", "Built CI/CD pipelines with Jenkins", ("Jenkins",)),
        ),
        requirements=(RequirementSpec("experience", EXPERIENCE.format(years=4)),),
        aliases={"Kubernetes": "K8s", "Amazon Web Services": "AWS", "Linux": "Unix"},
        related=("Amazon Web Services", "Amazon EC2"),
        instead_of_gate="Nomad",
    ),
)
JOB_BY_KEY = {job.key: job for job in JOBS}


@dataclass
class Scenario:
    id: str
    job: str
    family: str
    variant: int
    split: str
    grade: int
    eligibility: str
    category: str
    """The category the match calls for, apart from eligibility."""
    skills: dict[str, str | None]
    """Each job skill's true level: professional, internship, project, mentioned, or None."""
    duties: list[str]
    """Each job responsibility: shown, partly or absent."""
    name: str
    email: str
    text: str
    profile: dict[str, Any]


@dataclass
class _Position:
    title: str
    start: tuple[int, int | None] | None
    """(year, month); a month of None is a year alone; None is no dates at all."""
    end: tuple[int, int] | None
    """None while current."""
    duties: list[int] = field(default_factory=list)
    """The job's duties this work shows, by index."""
    tech: list[str] = field(default_factory=list)
    kind: str | None = None


@dataclass
class _Project:
    name: str
    context: str
    tech: list[str]


@dataclass
class _Draft:
    """A candidate being written, with what the job's skills and duties are in it."""

    job: JobSpec
    swap: dict[str, str] = field(default_factory=dict)
    """A job skill this resume writes otherwise: another spelling, or something else."""
    aliased: bool = False
    """Whether `swap` only spells the job's skills another way."""
    positions: list[_Position] = field(default_factory=list)
    projects: list[_Project] = field(default_factory=list)
    listed: list[str] = field(default_factory=list)
    duties: list[int] = field(default_factory=list)
    """The job duties the work shows, by index."""
    located: bool = True
    educated: bool = True
    degree: tuple[str, str, str] = ("B.Tech", "Computer Science", "bachelor")
    graduated: int = 2017


def _written(name: str, swap: Mapping[str, str]) -> str:
    return swap.get(name, name)


def _spelled(text: str, swap: Mapping[str, str]) -> str:
    """`text` with each swapped skill written the resume's way (longest names first)."""
    for name in sorted(swap, key=len, reverse=True):
        text = re.sub(rf"(?<![\w+#.]){re.escape(name)}(?![\w+#])", swap[name], text)
    return text


def _shown(year: int, month: int | None) -> str:
    return str(year) if month is None else f"{MONTH_NAMES[month - 1]} {year}"


def _iso(year: int, month: int | None) -> str:
    return str(year) if month is None else f"{year:04d}-{month:02d}"


def _draft(job: JobSpec, family: str, rng: random.Random) -> _Draft:
    required, preferred, gate = job.required, job.preferred, job.gate
    draft = _Draft(job)
    month = rng.randint(1, 9)
    title = job.role

    def strong_like(first_start: int, second: tuple[int, int]) -> None:
        draft.positions = [
            _Position(
                f"Senior {title}",
                (first_start, month),
                None,
                duties=[0, 1],
                tech=[*required, *preferred[:1]],
            ),
            _Position(
                title,
                (second[0], month),
                (second[1], month + 2),
                duties=[2],
                tech=[*required[:2], *preferred[1:]],
            ),
        ]
        draft.listed = [*required, *preferred]
        draft.graduated = second[0] - 1

    if family in ("strong", "aliases", "missing_gate"):
        strong_like(2022, (2018, 2021))
        if family == "aliases":
            draft.swap, draft.aliased = dict(job.aliases), True
        elif family == "missing_gate":  # no trace of the gate, nor of what implies it
            draft.swap = {gate: job.instead_of_gate}
            for position in draft.positions:
                position.tech = [name for name in position.tech if name not in job.implies_gate]
            draft.listed = [name for name in draft.listed if name not in job.implies_gate]
    elif family == "gap":  # two years out of work between the jobs: never held against them
        strong_like(2023, (2017, 2020))
    elif family in ("good", "related"):
        draft.positions = [
            _Position(title, (2021, month), None, duties=[0, 1], tech=list(required))
        ]
        draft.listed = list(required)
        if family == "related":
            draft.swap = {job.related[0]: job.related[1]}
    elif family == "partial":
        draft.positions = [
            _Position(title, (2022, month), None, duties=[0], tech=[gate, *required[1:2]])
        ]
        draft.listed = [gate, *required[1:2]]
    elif family == "overlap":  # a freelance job alongside the main one: months count once
        draft.positions = [
            _Position(title, (2021, 9), None, duties=[0, 1], tech=list(required)),
            _Position(
                f"Freelance {title}",
                (2022, 1),
                (2023, 6),
                tech=list(required[:2]),
                kind="freelance",
            ),
        ]
        draft.listed = list(required)
    elif family == "stuffed":  # every skill listed, none shown in the work
        draft.positions = [
            _Position("Software Engineer", (2021, month), None),
            _Position("Software Engineer", (2017, month), (2020, month + 2)),
        ]
        draft.listed = [*required, *preferred, *STUFFING]
    elif family == "projects":  # a recent graduate: the skills in projects, no work yet
        half = max(1, len(required) // 2)
        draft.projects = [
            _Project("Capstone", "academic", list(required[:half])),
            _Project("Weekend", "personal", list(required[half:])),
        ]
        draft.listed = list(required)
        draft.graduated = 2025
    elif family == "irrelevant":
        draft.positions = [
            _Position(
                "Accountant",
                (2020, month),
                None,
                tech=["Tally", "Microsoft Excel"],
            )
        ]
        draft.listed = ["Tally", "Microsoft Excel", "Accounting"]
        draft.degree = ("B.Com", "Commerce", "bachelor")
    elif family == "ambiguous":  # a year alone, a job without dates, no place, no degree
        draft.positions = [
            _Position(title, (2024, None), None, duties=[0], tech=list(required)),
            _Position("Software Engineer", None, None),
        ]
        draft.listed = list(required)
        draft.located = False
        draft.educated = False
    else:
        raise ValueError(f"unknown family {family}")
    for position in draft.positions:
        draft.duties += position.duties
    return draft


def _truth_levels(draft: _Draft) -> dict[str, str | None]:
    """Each job skill's best level, from what was written with it (not from reading it back)."""
    order = ("professional", "internship", "project", "mentioned")
    found: dict[str, str] = {}

    def saw(name: str, level: str) -> None:
        if name in draft.swap and not draft.aliased:
            return  # written as something else: not this skill
        current = found.get(name)
        if current is None or order.index(level) < order.index(current):
            found[name] = level

    for position in draft.positions:
        level = "internship" if position.kind == "internship" else "professional"
        for name in position.tech:
            saw(name, level)
        for index in position.duties:
            for name in draft.job.duties[index].skills:
                saw(name, level)
    for project in draft.projects:
        for name in project.tech:
            saw(name, "project")
    for name in draft.listed:
        saw(name, "mentioned")
    return {skill.name: found.get(skill.name) for skill in draft.job.skills}


def _duty_truth(draft: _Draft) -> list[str]:
    out = []
    for index, duty in enumerate(draft.job.duties):
        if index not in draft.duties:
            out.append("absent")
        elif not draft.aliased and any(name in duty.asked for name in draft.swap):
            out.append("partly")  # done with something other than what the job names
        else:
            out.append("shown")
    return out


def _write(
    draft: _Draft, rng: random.Random, fake: Faker, index: int
) -> tuple[str, str, str, dict[str, Any]]:
    """The resume's text and the parse a perfect reader would make of it."""
    job, swap = draft.job, draft.swap
    first, last = fake.first_name(), fake.last_name()
    name = f"{first} {last}"
    email = f"{first.lower()}.{last.lower()}.{index}@example.test"
    city = "Bengaluru"
    lines = [name, f"{email} | {city}" if draft.located else email, "", "Summary"]
    summary = (
        f"{job.role} who ships reliable software."
        if draft.positions and draft.positions[0].title != "Accountant"
        else "Graduate looking for a first role."
        if not draft.positions
        else "Accountant with a decade of client work."
    )
    lines += [summary, "", "Skills"]
    listed = [_written(skill, swap) for skill in dict.fromkeys(draft.listed)]
    lines += [", ".join(listed), ""]
    profile: dict[str, Any] = {
        "name": {"value": name, "quote": name},
        "email": {"value": email, "quote": email},
        "summary": {"value": summary, "quote": summary},
        "skills": [{"name": skill, "years": None, "quote": skill} for skill in listed],
        "total_experience_years": None,
        "positions": [],
        "projects": [],
        "education": [],
    }
    if draft.located:
        profile["location"] = {"value": city, "quote": city}
    if draft.positions:
        lines.append("Experience")
    for position in draft.positions:
        company = f"{fake.last_name()} {rng.choice(COMPANY_SUFFIXES)}"
        dates = ""
        start_iso = end_iso = None
        current = False
        if position.start is not None:
            start_iso = _iso(*position.start)
            if position.end is None:
                end_text, current = "Present", True
            else:
                end_text = _shown(*position.end)
                end_iso = _iso(*position.end)
            dates = f" ({_shown(*position.start)} - {end_text})"
        kind = f", {position.kind}" if position.kind else ""
        line = f"{position.title}, {company}{kind}{dates}"
        lines.append(line)
        done = (
            [_spelled(job.duties[at].done, swap) for at in position.duties]
            if position.duties
            else list(GENERIC_DUTIES)
            if position.title == "Software Engineer" and position.start is not None
            else ["Prepared monthly GST returns for clients"]
            if position.title == "Accountant"
            else []
        )
        lines += [f"- {duty}" for duty in done]
        tech = [_written(skill, swap) for skill in dict.fromkeys(position.tech)]
        if tech:
            lines.append("Tech stack: " + ", ".join(tech))
        profile["positions"].append(
            {
                "company": company,
                "title": position.title,
                "start": start_iso,
                "end": end_iso,
                "current": current,
                "employment_type": position.kind or "full_time",
                "quote": line,
                "responsibilities": [{"text": duty, "quote": duty} for duty in done],
                "technologies": tech,
                "technologies_quote": ", ".join(tech) if tech else None,
            }
        )
    if draft.projects:
        lines += ["", "Projects"]
    for project in draft.projects:
        tech = [_written(skill, swap) for skill in project.tech]
        title = f"{project.name} {rng.choice(('Tracker', 'Pipeline', 'Portal', 'Service'))}"
        article = "an" if project.context[0] in "aeiou" else "a"
        line = f"{title}: {article} {project.context} project built with {', '.join(tech)}"
        lines.append(line)
        profile["projects"].append(
            {
                "name": title,
                "description": f"{article.capitalize()} {project.context} project",
                "context": project.context,
                "technologies": tech,
                "technologies_quote": ", ".join(tech),
                "quote": line,
            }
        )
    if draft.educated:
        degree, subject, level = draft.degree
        institution = f"{fake.city()} Institute of Technology"
        line = f"{degree}, {subject}, {institution}, {draft.graduated}"
        lines += ["", "Education", line]
        profile["education"].append(
            {
                "institution": institution,
                "degree": degree,
                "field": subject,
                "level": level,
                "status": "completed",
                "end": str(draft.graduated),
                "quote": line,
            }
        )
    return name, email, "\n".join(lines) + "\n", profile


def scenarios(*, seed: int = 41) -> list[Scenario]:
    """The whole set, the same for the same seed."""
    fake = Faker("en_IN")
    fake.seed_instance(seed)
    out: list[Scenario] = []
    index = 0
    for job in JOBS:
        for family in FAMILIES:
            for variant in range(VARIANTS):
                rng = random.Random(f"{seed}:{job.key}:{family}:{variant}")  # noqa: S311 (made-up data)
                draft = _draft(job, family, rng)
                name, email, text, profile = _write(draft, rng, fake, index)
                out.append(
                    Scenario(
                        id=f"{job.key}-{family}-{variant}",
                        job=job.key,
                        family=family,
                        variant=variant,
                        split=SPLITS[variant],
                        grade=GRADES[family],
                        eligibility=ELIGIBILITY[family],
                        category=CATEGORY[family],
                        skills=_truth_levels(draft),
                        duties=_duty_truth(draft),
                        name=name,
                        email=email,
                        text=text,
                        profile=profile,
                    )
                )
                index += 1
    return out


def in_split(items: Sequence[Scenario], split: str) -> list[Scenario]:
    return [item for item in items if split in ("both", item.split)]


def write(out: Path, *, seed: int = 41) -> list[Scenario]:
    """`jobs.json`, `truth.jsonl` and each resume as text, for reading by eye or by the AI."""
    items = scenarios(seed=seed)
    (out / "resumes").mkdir(parents=True, exist_ok=True)
    (out / "jobs.json").write_text(
        json.dumps([asdict(job) for job in JOBS], indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    with (out / "truth.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for item in items:
            row = {key: value for key, value in asdict(item).items() if key != "text"}
            handle.write(json.dumps(row) + "\n")
    for item in items:
        (out / "resumes" / f"{item.id}.txt").write_text(item.text, encoding="utf-8", newline="\n")
    return items
