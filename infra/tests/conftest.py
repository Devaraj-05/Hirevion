"""The manifests as a release would send them, once per environment."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

INFRA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(INFRA))  # for `scripts.render`

from scripts.render import render, values_from  # noqa: E402

ENVIRONMENTS = ("dev", "staging", "production")
Manifest = dict[str, Any]


def rendered(environment: str) -> str:
    kubectl = shutil.which("kubectl")
    if kubectl is None:
        pytest.skip("kubectl isn't here (Docker Desktop brings one)")
    overlay = INFRA / "k8s" / "overlays" / environment
    built = subprocess.run(  # noqa: S603 (our own folder)
        [kubectl, "kustomize", str(overlay)], capture_output=True, text=True, encoding="utf-8"
    )
    assert built.returncode == 0, built.stderr
    given: dict[str, object] = {}
    for path in (INFRA / "tests" / "release.example.json", overlay / "answers.json"):
        given |= json.loads(path.read_text(encoding="utf-8"))
    return render(built.stdout, values_from(given, "1.0.0"))


@pytest.fixture(scope="session", params=ENVIRONMENTS)
def manifests(request: pytest.FixtureRequest) -> list[Manifest]:
    return [m for m in yaml.safe_load_all(rendered(request.param)) if m]
