"""What `hv whole-path` (audit Q45) works with: a made-up job, three made-up people and their
resumes, what the candidate says in the interview, and the answers of the AI vendor's stand-in.

Only the vendor is made up. The files are real files, read and checked by the product as a
recruiter's are: a quote that isn't in the resume is dropped here as it would be anywhere."""

from __future__ import annotations

import json
import random
import re
from collections.abc import Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from hirevion_core.ai.mock import respond_with
from hirevion_core.ai.types import ChatMessage
from hirevion_core.documents import jd, resume
from hirevion_core.screening import evidence

from .bulk_worker import answer
from .screening_eval import LexicalReader
from .synthetic_resumes import Position, Truth, lines, render

VOICE_RATE = 24_000
ANSWERS = 30
"""How many different answers the stand-in for the recogniser knows (`load_sound.ANSWERS`)."""
SET = "set.json"

JOB_TITLE = "Platform Engineer"
JOB_LINES = (
    JOB_TITLE,
    "Hybrid, Chennai",
    "",
    "About the role",
    "You look after the services our customers' teams work with every day.",
    "",
    "Responsibilities",
    "Run Kubernetes clusters",
    "Build internal tools in Python",
    "",
    "Requirements",
    "4+ years of Python is required",
    "Experience with PostgreSQL is required",
    "Experience with Kubernetes",
    "",
    "Nice to have",
    "Go",
)


def _skill(name: str, quote: str) -> dict[str, str]:
    return {"name": name, "quote": quote}


JOB_READ: dict[str, Any] = {
    "title": JOB_TITLE,
    "required_skills": [
        _skill("Python", "4+ years of Python is required"),
        _skill("PostgreSQL", "Experience with PostgreSQL is required"),
        _skill("Kubernetes", "Experience with Kubernetes"),
    ],
    "preferred_skills": [_skill("Go", "Go")],
    "experience_min": 4,
    "experience_quote": "4+ years of Python is required",
    "responsibilities": [
        {"text": line, "quote": line}
        for line in ("Run Kubernetes clusters", "Build internal tools in Python")
    ],
    "location": "Chennai",
    "work_model": "hybrid",
}


def _person(
    name: str, phone: str, skills: list[str], positions: list[Position], summary: str
) -> Truth:
    given = name.split()[0].lower()
    return Truth(
        file=f"{given}.pdf",
        format="pdf",
        family="backend",
        name=name,
        email="",
        phone=phone,
        location="Chennai",
        summary=summary,
        skills=skills,
        positions=positions,
        institutions=["Example Institute of Technology"],
        degrees=["B.Tech"],
        certifications=[],
        languages=["English", "Tamil"],
        links=[],
        projects=[],
    )


# From the best fit for the job to the worst.
PEOPLE = (
    _person(
        "Meera Iyer",
        "9845012345",
        ["Python", "PostgreSQL", "Kubernetes", "Go"],
        [
            Position(
                "Platform Engineer",
                "Globex Analytics",
                2020,
                None,
                technologies=["Python", "Kubernetes", "PostgreSQL"],
            )
        ],
        "Platform engineer who runs Kubernetes clusters and builds internal tools in Python.",
    ),
    _person(
        "Arjun Menon",
        "9845023456",
        ["Python", "MySQL"],
        [
            Position(
                "Backend Developer", "Initech Labs", 2022, None, technologies=["Python", "MySQL"]
            )
        ],
        "Backend developer.",
    ),
    _person(
        "Kabir Rao",
        "9845034567",
        ["Figma", "Photoshop"],
        [Position("Visual Designer", "Umbrella Studio", 2023, None, technologies=["Figma"])],
        "Visual designer.",
    ),
)

CODE = """def merge_intervals(rows):
    merged = []
    for start, end in sorted(rows):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged
"""
"""A right answer to the mock AI's coding question (`interviews.plan`)."""


def _known(text: str) -> Truth | None:
    """Whose resume this is, with the address of this run, which only the resume has."""
    person = next((one for one in PEOPLE if one.name in text), None)
    email = re.search(r"[\w.+-]+@[\w.-]+\.test", text)
    return replace(person, email=email.group()) if person and email else None


def read_job(messages: Sequence[ChatMessage]) -> dict[str, Any]:
    return JOB_READ if JOB_TITLE in messages[-1]["content"] else {}


def read_resume(messages: Sequence[ChatMessage]) -> dict[str, Any]:
    text = messages[-1]["content"]
    person = _known(text)
    return answer(asdict(person), text) if person else {}


def answer_as_the_vendor() -> None:
    """The mock AI has no answer of its own for these three; for all others it has."""
    respond_with(jd.PURPOSE, read_job)
    respond_with(resume.PURPOSE, read_resume)
    respond_with(evidence.PURPOSE, LexicalReader())


def write_set(folder: Path, mark: str) -> None:
    """The job description, the resumes and `set.json`, which tells the browser's side what
    they are. `mark` makes this run's addresses its own."""
    folder.mkdir(parents=True, exist_ok=True)
    rng = random.Random(45)  # noqa: S311 - made-up data, not secrets
    people = []
    for one in PEOPLE:
        first, last = one.name.lower().split()
        person = replace(one, email=f"{first}.{last}.{mark}@example.test")
        (folder / person.file).write_bytes(render(person, rng, lines(person, rng)))
        people.append({"name": person.name, "email": person.email, "resume": person.file})
    description = "platform-engineer.txt"
    (folder / description).write_text("\n".join(JOB_LINES) + "\n", encoding="utf-8", newline="\n")
    told = {
        "mark": mark,
        "job": {"title": JOB_TITLE, "description": description},
        "people": people,
        "code": CODE,
    }
    (folder / SET).write_text(json.dumps(told, indent=2), encoding="utf-8")


def write_voice(folder: Path) -> None:
    """The candidate's sentences as sound, with `voice.json` to say what each one says. The words
    are marked in the sound (`load_sound`), so the recogniser's stand-in writes down only what
    really came through the browser's microphone and the media server."""
    import numpy as np

    from hirevion_voice_bench.audio import write_wav
    from hirevion_voice_bench.load_sound import CONFIRM, STOP, sentence, words_of

    folder.mkdir(parents=True, exist_ok=True)
    said: dict[str, dict[str, str]] = {}
    names = {number: f"answer-{number + 1}" for number in range(ANSWERS)}
    for number, name in {**names, STOP: "stop", CONFIRM: "confirm"}.items():
        sound = np.concatenate(words_of(number, VOICE_RATE))
        write_wav(folder / f"{name}.wav", sound, VOICE_RATE)
        said[name] = {"file": f"{name}.wav", "text": sentence(number)}
    (folder / "voice.json").write_text(json.dumps(said, indent=2), encoding="utf-8")
