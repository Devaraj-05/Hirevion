"""`hv taxonomy import-esco`: ESCO's skills under the curated taxonomy (C8-36, ADR-0094)."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from hirevion_core.jobs.esco import EscoPackage, ImportCounts
from hirevion_devcli import cli
from hirevion_devcli.cli import app

runner = CliRunner()
FIXTURE = Path(__file__).parents[3] / "backend" / "core" / "tests" / "data" / "esco"


def said(output: str) -> str:
    return " ".join(output.split())


def esco_repo(root: Path, monkeypatch: pytest.MonkeyPatch) -> list[EscoPackage]:
    (root / "MASTER_IMPLEMENTATION_PLAN.md").write_text("# plan\n", encoding="utf-8")
    (root / ".env.example").write_text("POSTGRES_PASSWORD=\n", encoding="utf-8")
    (root / ".env").write_text("POSTGRES_PASSWORD=local\n", encoding="utf-8")
    monkeypatch.chdir(root)
    imported: list[EscoPackage] = []

    async def into_database(package: EscoPackage) -> ImportCounts:
        imported.append(package)
        return ImportCounts(attached=3, added=4, aliases=9, related=2, broader=1, skipped=0)

    monkeypatch.setattr(cli, "import_esco_into_database", into_database)
    return imported


def test_the_package_is_read_imported_and_attributed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    imported = esco_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["taxonomy", "import-esco", str(FIXTURE)])
    assert result.exit_code == 0, result.output
    assert len(imported) == 1 and len(imported[0].skills) == 6
    words = said(result.output)
    assert "6 ESCO skills read" in words
    assert "3 attached to curated skills, 4 added, 9 aliases, 2 related, 1 broader" in words
    assert "This service uses the ESCO classification of the European Commission." in words


def test_a_package_in_another_shape_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    imported = esco_repo(tmp_path, monkeypatch)
    folder = tmp_path / "wrong"
    folder.mkdir()
    (folder / "skills_en.csv").write_text("uri,label\nx,y\n", encoding="utf-8")
    result = runner.invoke(app, ["taxonomy", "import-esco", str(folder)])
    assert result.exit_code == 1
    assert "lacks the columns" in said(result.output)
    assert imported == []


def test_licenses_names_the_data_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    from hirevion_devcli import licenses

    monkeypatch.setattr(licenses, "run_python", lambda root: [])
    result = runner.invoke(app, ["licenses", "--python"])
    assert result.exit_code == 0, result.output
    assert "This service uses the ESCO classification of the European Commission" in said(
        result.output
    )
    assert "docs/legal/data-sources.md" in said(result.output)
