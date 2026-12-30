"""What the runbooks point at is there: files, headings, commands and Terraform's names."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCUMENTS = [
    ROOT / "infra" / "README.md",
    ROOT / "docs" / "runbooks" / "cloud-deployment.md",
    ROOT / "docs" / "runbooks" / "cloud-disaster-recovery.md",
    ROOT / "docs" / "architecture" / "adr" / "0171-the-cloud-as-code.md",
]


def anchors(document: Path) -> set[str]:
    headings = re.findall(r"^#+ (.+)$", document.read_text(encoding="utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda d: d.name)
def test_every_link_leads_somewhere(document: Path) -> None:
    links = re.findall(r"\]\(([^)\s]+)\)", document.read_text(encoding="utf-8"))
    assert links
    for link in links:
        if link.startswith("https://"):
            continue
        name, _, anchor = link.partition("#")
        target = (document.parent / name).resolve() if name else document
        assert target.exists(), link
        if anchor:
            assert anchor in anchors(target), link


def test_the_settings_a_person_is_told_to_change_exist() -> None:
    variables = (ROOT / "infra" / "terraform" / "variables.tf").read_text(encoding="utf-8")
    release = (ROOT / "infra" / "scripts" / "release.sh").read_text(encoding="utf-8")
    known = set(re.findall(r'^variable "(\w+)"', variables, re.MULTILINE))
    fields = r"^\s+(\w+)\s+= (?:optional\()?(?:string|number|bool|list|object)"
    known |= set(re.findall(fields, variables, re.MULTILINE))
    known |= {"hirevion_admin"}  # the database's administrator
    known |= {"location", "storage_account_name", "container_name", "name_servers"}
    told = set()
    for document in DOCUMENTS[1:3]:
        text = re.sub(r"```.*?```", "", document.read_text(encoding="utf-8"), flags=re.DOTALL)
        told |= set(re.findall(r"`([a-z]+(?:_[a-z]+)+)(?: = [^`]*)?`", text))
    assert told - known == set()
    assert "FIRST_RELEASE" in release
    for verb in ("build", "deploy", "rollback"):
        assert re.search(rf"^\s+{verb}\)", release, re.MULTILINE), verb
