"""Reading an ESCO CSV package (C8-36, ADR-0094): a folder or a zip, its columns checked."""

import zipfile
from pathlib import Path

import pytest

from hirevion_core.jobs.esco import ATTRIBUTION, EscoFormatError, read_package

FIXTURE = Path(__file__).parent / "data" / "esco"


def test_a_folder_is_read() -> None:
    package = read_package(FIXTURE)
    by_uri = {skill.uri: skill for skill in package.skills}
    python = by_uri["http://data.europa.eu/esco/skill/test-python"]
    assert python.label == "Python (computer programming)"
    assert python.alternatives == ("Python", "python coding")
    assert python.kind == "knowledge"
    # Obsolete concepts aren't read.
    assert "http://data.europa.eu/esco/skill/test-old" not in by_uri
    assert len(package.skills) == 6
    assert (
        "http://data.europa.eu/esco/skill/test-budgets",
        "http://data.europa.eu/esco/skill/test-negotiate",
    ) in package.related
    assert package.broader == [
        (
            "http://data.europa.eu/esco/skill/test-kubernetes",
            "http://data.europa.eu/esco/skill/test-orchestration",
        )
    ]
    assert "European Commission" in ATTRIBUTION


def test_a_zip_is_read_the_same(tmp_path: Path) -> None:
    bundle = tmp_path / "ESCO dataset - v1.2.1 - classification - en - csv.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        for file in FIXTURE.iterdir():
            archive.write(file, f"v1.2.1/{file.name}")
    assert read_package(bundle) == read_package(FIXTURE)


def test_a_package_in_another_shape_is_refused(tmp_path: Path) -> None:
    (tmp_path / "skills_en.csv").write_text("uri,label\nx,y\n", encoding="utf-8")
    with pytest.raises(EscoFormatError, match="preferredLabel"):
        read_package(tmp_path)
    empty = tmp_path / "nothing"
    empty.mkdir()
    with pytest.raises(EscoFormatError, match="skills_en"):
        read_package(empty)
