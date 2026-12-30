"""The container files: pinned, without root, with a health check, and none that would take a
secret or the whole repository with it."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = [
    "backend/api/Dockerfile",
    "backend/interview_agent/Dockerfile",
    "backend/vision_agent/Dockerfile",
    "recruitment-platform/Dockerfile",
    "infra/images/edge/Dockerfile",
]


@pytest.mark.parametrize("name", FILES)
def test_a_container_file_keeps_the_rules(name: str) -> None:
    text = (ROOT / name).read_text(encoding="utf-8")
    stages = {match.lower() for match in re.findall(r"^FROM \S+ AS (\S+)", text, re.MULTILINE)}
    for image in re.findall(r"^FROM (\S+)", text, re.MULTILINE):
        assert image in stages or re.search(r"@sha256:[0-9a-f]{64}$", image), image
    last = text[text.rindex("\nFROM ") :]
    assert re.search(r"^USER 10001$", last, re.MULTILINE)
    assert "HEALTHCHECK" in last
    allowed = (ROOT / f"{name}.dockerignore").read_text(encoding="utf-8").splitlines()
    rules = [line for line in allowed if line and not line.startswith("#")]
    assert rules[0] == "*", "the context is a list of what may come in, not of what may not"


def test_every_image_a_release_builds_is_used() -> None:
    release = (ROOT / "infra" / "scripts" / "release.sh").read_text(encoding="utf-8")
    for name in FILES:
        assert name in release, name
    for language in (ROOT / "infrastructure" / "code-runner").iterdir():
        assert language.name in release, language.name
