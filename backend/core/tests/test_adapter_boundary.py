"""The provider boundary (D6-2 SP-20; PRD §76 "do not hard-code provider-specific logic into core
recruitment services"; ADR-0064): a lint rule, run with the tests. Outside
`hirevion_core/integrations/adapters/`, no Python source in the backend names an ATS provider or
its API host. The custom REST adapter is configuration, so it has no name to leak."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = next(
    p for p in Path(__file__).resolve().parents if (p / "MASTER_IMPLEMENTATION_PLAN.md").exists()
)
SOURCES = [
    ROOT / "backend/core/src",
    ROOT / "backend/api/src",
    ROOT / "backend/interview_agent/src",
]
ADAPTERS = ROOT / "backend/core/src/hirevion_core/integrations/adapters"
# Provider names anywhere in an identifier, URL or comment ("GreenhouseClient", "api.lever.co"),
# but not ordinary words ("leverage"): Lever only when not followed by a lower-case letter.
PROVIDERS = re.compile(
    r"(?i:greenhouse|workday|successfactors|icims|taleo|oracle[\s_-]*recruiting|sap[\s_-]*sf\b)"
    r"|\b[Ll]ever(?![a-z])"
)


def offenders() -> list[str]:
    found: list[str] = []
    for root in SOURCES:
        for path in root.rglob("*.py"):
            if ADAPTERS in path.parents:
                continue
            for number, line in enumerate(path.read_text("utf-8").splitlines(), start=1):
                if PROVIDERS.search(line):
                    found.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()[:80]}")
    return found


def test_provider_code_stays_inside_the_adapters() -> None:
    assert offenders() == [], "move provider-specific code into integrations/adapters/"


def test_the_rule_catches_a_provider_named_in_core(tmp_path: Path) -> None:
    assert PROVIDERS.search("client = GreenhouseClient()") is not None
    assert PROVIDERS.search("url = 'https://api.lever.co/v1'") is not None
    assert PROVIDERS.search("# the custom REST adapter maps fields") is None
    assert PROVIDERS.search("to leverage the mapping") is None
    assert PROVIDERS.search("class LeverAdapter:") is not None
