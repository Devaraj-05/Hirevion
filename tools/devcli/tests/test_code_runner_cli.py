"""`hv code-images`: every image the runner looks for has a folder, and a wrong name is said."""

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from hirevion_core.coding.sandbox.drivers import MACHINES
from hirevion_devcli import code_runner
from hirevion_devcli.cli import app

ROOT = Path(__file__).resolve().parents[3]


def test_every_image_has_its_folder_and_every_language_its_image() -> None:
    for name in code_runner.IMAGES:
        assert (ROOT / code_runner.SOURCES / name / "Dockerfile").is_file()
    assert {machine.image for machine in MACHINES.values()} == set(code_runner.IMAGES)


def test_only_the_named_images_are_built_and_a_failure_is_the_exit_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[str] = []

    def run(command: list[str], **_: Any) -> Any:
        built.append(command[4])
        return type("Done", (), {"returncode": 1 if command[4].endswith("java:1") else 0})()

    monkeypatch.setattr(code_runner.subprocess, "run", run)
    good = CliRunner().invoke(app, ["code-images", "python", "node"])
    assert good.exit_code == 0 and built == ["hirevion-code-python:1", "hirevion-code-node:1"]
    bad = CliRunner().invoke(app, ["code-images", "java"])
    assert bad.exit_code == 1 and "java" in bad.output
    wrong = CliRunner().invoke(app, ["code-images", "cobol"])
    assert wrong.exit_code == 2 and "cobol" in wrong.output and len(built) == 3
