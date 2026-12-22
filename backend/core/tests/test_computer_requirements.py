"""One definition of what a candidate's computer needs (Q17, Q18; ADR-0110)."""

import re
from pathlib import Path

import pytest

from hirevion_core.interviews import invitations
from hirevion_core.interviews.computer_requirements import (
    computer_requirements,
    portal_requirements,
    system_requirements,
)
from hirevion_core.mail.render import render

from .test_mail_render import INTERVIEW

ROOT = Path(__file__).resolve().parents[3]
# A bandwidth, or a size said to be free or needed, is a requirement. None of these files may
# carry one of its own: the numbers come from computer_requirements.json.
_A_REQUIREMENT = re.compile(r"\d+\s?Mbps|\d+\s?GB of (free|memory|disk)|22H2", re.IGNORECASE)


def test_the_published_network_is_five_with_ten_recommended() -> None:
    """Audit Q18: 5 Mbps of upload is the least, and 10 is what we recommend."""
    network = computer_requirements()["network"]
    assert (network["minimum_upload_mbps"], network["recommended_upload_mbps"]) == (5, 10)
    assert "Internet with at least 5 Mbps upload (10 Mbps recommended)" in system_requirements()


def test_every_need_says_why_and_the_recommended_is_never_less() -> None:
    needs = computer_requirements()
    for name in ("windows", "processor", "memory", "disk", "camera", "network"):
        assert needs[name]["why"], name
    assert needs["windows"]["recommended_build"] > needs["windows"]["minimum_build"]
    for name in ("memory", "disk"):
        assert needs[name]["recommended_free_gb"] > needs[name]["minimum_free_gb"]
    network = needs["network"]
    assert network["voice_fails"]["upload_mbps"] < network["minimum_upload_mbps"]
    assert network["voice_fails"]["loss_percent"] > network["warn"]["loss_percent"]
    assert network["voice_fails"]["round_trip_ms"] > network["warn"]["round_trip_ms"]


def test_the_lines_carry_every_number_of_the_definition() -> None:
    needs = computer_requirements()
    text = "\n".join(system_requirements())
    for value in (
        needs["windows"]["minimum_name"],
        needs["windows"]["recommended_name"],
        f"{needs['memory']['minimum_free_gb']} GB of free memory",
        f"{needs['disk']['minimum_free_gb']} GB of free disk space",
        f"({needs['memory']['recommended_free_gb']} GB recommended)",
        f"({needs['disk']['recommended_free_gb']} GB recommended)",
        f"{needs['camera']['minimum_width']} x {needs['camera']['minimum_height']}",
        "microphone",
        "speakers",
    ):
        assert value in text


def test_the_invitation_and_the_portal_say_the_same() -> None:
    lines = list(system_requirements())
    assert invitations.requirements({}) == lines
    assert portal_requirements()[: len(lines)] == lines
    for mode in ("optional", "required"):
        assert invitations.requirements({"third_eye": mode})[-1].endswith(f"({mode})")


@pytest.mark.parametrize("locale", ["en-IN", "en-US"])
def test_the_emailed_requirements_are_those_lines(locale: str) -> None:
    context = {**INTERVIEW, "requirements": "\n".join(system_requirements())}
    mail = render("interview_invitation", locale, context)
    for line in system_requirements():
        assert line in mail.text
        assert line in mail.html


@pytest.mark.parametrize(
    "folder",
    [
        "backend/core/src/hirevion_core/mail/templates",
        "recruitment-platform/messages",
        "ai-interviewer-desktop/src/i18n",
    ],
)
def test_no_wording_keeps_its_own_copy_of_a_requirement(folder: str) -> None:
    for path in sorted((ROOT / folder).rglob("*")):
        if path.suffix not in {".j2", ".json"}:
            continue
        found = _A_REQUIREMENT.search(path.read_text(encoding="utf-8"))
        assert found is None, f"{path.relative_to(ROOT)} has its own copy: {found and found[0]}"
