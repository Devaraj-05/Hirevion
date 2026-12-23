"""PRD §83 on the portal: what an interview may collect, and the six policies.

The policies are the drafts in `docs/policies/` (D1), read from `HV_POLICIES_DIR` or, by
default, the repository's own copy. Organisations' own texts arrive with SP-22.

Each policy has versions (`versions.json`, newest first; Q165, ADR-0128). A consent records the
versions the candidate was shown; older ones stay readable, and a `material` change since then
means they are asked again.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
from typing import Any

from hirevion_core.interview_session.briefing import CONSENT_PURPOSES
from hirevion_core.locales import DEFAULT_LOCALE, LOCALES, resolve_locale

log = logging.getLogger(__name__)

# §83's collection list, in its order: the same purposes the interview notice itemises.
DISCLOSURES: tuple[str, ...] = CONSENT_PURPOSES
# §83's six documents, in its order, by file name.
POLICY_KEYS: tuple[str, ...] = (
    "privacy",
    "recording",
    "proctoring",
    "data-retention",
    "deletion",
    "support",
)


@dataclass(frozen=True, slots=True)
class Policy:
    key: str
    title: str
    body: str
    """Markdown, without the title line."""
    version: str = ""
    """The version's date, as in `versions.json`."""


@dataclass(frozen=True, slots=True)
class PolicyVersion:
    version: str
    material: bool
    """Whether it changed something candidates had agreed to."""
    changes: str


def policies_dir() -> Path | None:
    """`HV_POLICIES_DIR`, else `docs/policies` of the repository this code runs from."""
    configured = os.environ.get("HV_POLICIES_DIR")
    if configured:
        return Path(configured)
    for parent in Path(__file__).resolve().parents:
        if (parent / "MASTER_IMPLEMENTATION_PLAN.md").exists():
            return parent / "docs" / "policies"
    return None


def _parse(key: str, text: str) -> Policy:
    lines = text.strip().splitlines()
    title = key
    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip()
        lines = lines[1:]
    return Policy(key=key, title=title, body="\n".join(lines).strip())


def current_policies(locale: str | None = DEFAULT_LOCALE) -> tuple[Policy, ...]:
    """The policies this process serves in `locale` (any other value reads the default)."""
    return _policies_in(resolve_locale(locale))


@cache
def _policies_in(locale: str) -> tuple[Policy, ...]:
    """Read once per shipped language (so the cache holds at most one entry each), as policies
    only change with a deployment. A missing folder is logged, since §83 then goes unmet."""
    directory = policies_dir()
    policies = tuple(load_policies(directory, locale))
    if len(policies) < len(POLICY_KEYS):
        log.error(
            "The candidate portal serves %d of %d policies from %s; set HV_POLICIES_DIR",
            len(policies),
            len(POLICY_KEYS),
            directory,
        )
    return policies


def load_policies(directory: Path | None, locale: str | None = None) -> list[Policy]:
    """The six policies that exist under `directory`, in §83's order. A language's own text
    (`<locale>/<key>.md`, PRD §102) is used where it exists, else the shared one."""
    if directory is None or not directory.is_dir():
        return []
    listed = load_versions(directory)
    policies: list[Policy] = []
    for key in POLICY_KEYS:
        versions = listed.get(key) or [PolicyVersion("", False, "")]
        policy = _read(directory, key, versions[0].version, locale)
        if policy is not None:
            policies.append(policy)
    return policies


def _read(folder: Path, key: str, version: str, locale: str | None) -> Policy | None:
    own = folder / locale / f"{key}.md" if locale in LOCALES else None
    path = own if own is not None and own.is_file() else folder / f"{key}.md"
    if not path.is_file():
        return None
    return replace(_parse(key, path.read_text(encoding="utf-8")), version=version)


def load_versions(directory: Path | None) -> dict[str, list[PolicyVersion]]:
    """Each policy's versions, newest first; empty when the folder has no list."""
    path = directory / "versions.json" if directory is not None else None
    if path is None or not path.is_file():
        return {}
    stored: dict[str, list[dict[str, Any]]] = json.loads(path.read_text(encoding="utf-8"))
    return {
        key: [PolicyVersion(v["version"], bool(v["material"]), v["changes"]) for v in stored[key]]
        for key in POLICY_KEYS
        if key in stored
    }


@cache
def policy_versions() -> dict[str, list[PolicyVersion]]:
    return load_versions(policies_dir())


def current_versions() -> dict[str, str]:
    """The version of each policy a candidate is shown now: kept with their consent."""
    return {key: versions[0].version for key, versions in policy_versions().items() if versions}


def policy_text(key: str, version: str | None, locale: str | None) -> Policy | None:
    """One policy as it is now, or as an earlier `version` said it."""
    directory = policies_dir()
    versions = policy_versions().get(key, [])
    if directory is None or not versions:
        return None
    if version is None or version == versions[0].version:
        return _read(directory, key, versions[0].version, locale)
    if all(version != known.version for known in versions):
        return None
    return _read(directory / "archive" / version, key, version, locale)


def changed_since(shown: Mapping[str, str]) -> list[str]:
    """The policies with a material change since the versions in `shown`. A version this process
    doesn't know (a newer deployment recorded it) isn't a change the candidate missed."""
    changed = []
    for key, versions in policy_versions().items():
        names = [version.version for version in versions]
        if key not in shown or shown[key] not in names:
            continue
        if any(version.material for version in versions[: names.index(shown[key])]):
            changed.append(key)
    return changed
