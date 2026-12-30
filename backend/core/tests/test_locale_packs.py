"""Language packs (PRD §102; ADR-0062): every shipped language has every pack, in every app,
with the same keys, so adding a language can't leave a screen, an email or a notice untranslated
without a failing test."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from hirevion_core.candidate_portal import notices
from hirevion_core.candidate_portal.notices import POLICY_KEYS, PolicyVersion, load_policies
from hirevion_core.interview_session.briefing import (
    CONSENT_PURPOSES,
    NOTICE_VERSION,
    PACKS,
    instructions_for,
    notice_rights,
    notice_text,
)
from hirevion_core.interview_session.choices import GROUPS
from hirevion_core.locales import DEFAULT_LOCALE, LOCALES, resolve_locale
from hirevion_core.mail.render import MAIL_TEMPLATES

REPO = next(
    p for p in Path(__file__).resolve().parents if (p / "MASTER_IMPLEMENTATION_PLAN.md").exists()
)
UI_PACKS = (
    "recruitment-platform/messages/{locale}.json",
    "ai-interviewer-desktop/src/i18n/{locale}.json",
    "third-eye/src/i18n/{locale}.json",
)
MAIL = REPO / "backend/core/src/hirevion_core/mail/templates"


def keys(tree: Any, prefix: str = "") -> set[str]:
    if isinstance(tree, dict):
        return set().union(*(keys(v, f"{prefix}{k}.") for k, v in tree.items())) or {prefix}
    return {prefix.rstrip(".")}


@pytest.mark.parametrize("pack", UI_PACKS)
def test_every_ui_pack_exists_for_every_language_with_the_same_keys(pack: str) -> None:
    by_locale = {
        locale: keys(json.loads((REPO / pack.format(locale=locale)).read_text("utf-8")))
        for locale in LOCALES
    }
    reference = by_locale[DEFAULT_LOCALE]
    for locale, found in by_locale.items():
        assert found == reference, f"{pack} for {locale}: {sorted(found ^ reference)[:10]}"


def test_the_web_app_ships_the_same_languages() -> None:
    source = (REPO / "recruitment-platform/src/i18n/locales.ts").read_text("utf-8")
    listed = re.search(r"LOCALES = \[([^\]]*)\]", source)
    assert listed is not None
    assert tuple(re.findall(r'"([^"]+)"', listed.group(1))) == LOCALES


def test_every_email_exists_in_every_language() -> None:
    for locale in LOCALES:
        for template in MAIL_TEMPLATES:
            for part in ("subject.txt", "txt", "html"):
                assert (MAIL / locale / f"{template}.{part}.j2").is_file(), (locale, template, part)


def test_the_interview_instructions_and_notice_exist_in_every_language() -> None:
    reference = PACKS[DEFAULT_LOCALE]
    for locale in LOCALES:
        pack = PACKS[locale]
        assert set(pack["notices"]) == set(reference["notices"]) >= set(CONSENT_PURPOSES)
        assert len(pack["instructions"]) == len(reference["instructions"]) > 0
    # An unknown language reads the default pack.
    assert instructions_for("fr-FR") == instructions_for(DEFAULT_LOCALE)
    assert notice_text("camera", "xx") == notice_text("camera", DEFAULT_LOCALE)
    assert resolve_locale(None) == DEFAULT_LOCALE


def test_a_language_s_own_policy_text_wins_over_the_shared_one(tmp_path: Path) -> None:
    for key in POLICY_KEYS:
        (tmp_path / f"{key}.md").write_text(f"# {key}\n\nShared text.", "utf-8")
    (tmp_path / "en-US").mkdir()
    (tmp_path / "en-US" / "privacy.md").write_text("# Privacy policy\n\nUS text.", "utf-8")
    us = {p.key: p for p in load_policies(tmp_path, "en-US")}
    assert us["privacy"].body == "US text." and us["recording"].body == "Shared text."
    assert {p.key: p.body for p in load_policies(tmp_path, "en-IN")}["privacy"] == "Shared text."
    # A folder for a language we don't ship is never read.
    (tmp_path / "xx").mkdir()
    (tmp_path / "xx" / "privacy.md").write_text("# x\n\nNot shipped.", "utf-8")
    assert {p.key: p.body for p in load_policies(tmp_path, "xx")}["privacy"] == "Shared text."


def test_shipped_policy_folders_are_shipped_languages() -> None:
    policies = REPO / "docs/policies"
    for folder in (p for p in policies.iterdir() if p.is_dir() and p.name != "archive"):
        assert folder.name in LOCALES, folder
        assert {p.stem for p in folder.glob("*.md")} <= set(POLICY_KEYS), folder


# What a candidate is asked, in every language, by the version consents are given to. Editing it
# fails here until NOTICE_VERSION changes (so older consents are asked again) and the pin with it.
NOTICE_PINS = {"2026-12-24": "8f8a8f541ffd7103671b20f64a50f88b51ebeca92e0ea73897539ae7f3913439"}


def test_a_notice_change_in_any_language_needs_a_new_notice_version() -> None:
    asked = {
        locale: {part: pack[part] for part in ("notices", "groups", "rights")}
        for locale, pack in sorted(PACKS.items())
        if locale in LOCALES  # the interview's own languages: tests/languages/test_catalogue.py
    }
    digest = hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()
    assert NOTICE_PINS.get(NOTICE_VERSION) == digest


def test_every_language_has_the_same_groups_and_rights() -> None:
    for locale in LOCALES:
        pack = PACKS[locale]
        assert tuple(pack["groups"]) == GROUPS
        assert all(set(group) == {"title", "text"} for group in pack["groups"].values())
        assert set(pack["rights"]) == set(PACKS[DEFAULT_LOCALE]["rights"])
        assert "{email}" in pack["rights"]["contact"]
        said = notice_rights(locale, "help@acme.example")
        assert any("help@acme.example" in line for line in said)
        assert not any("{" in line for line in said)


# The policies' versions (Q165, ADR-0128).


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_text("utf-8").replace("\r\n", "\n").encode()).hexdigest()


def test_a_policy_change_needs_a_new_version_and_keeps_the_old_text() -> None:
    folder = REPO / "docs/policies"
    listed = json.loads((folder / "versions.json").read_text("utf-8"))
    assert tuple(listed) == POLICY_KEYS
    for key, versions in listed.items():
        dates = [version["version"] for version in versions]
        assert dates == sorted(set(dates), reverse=True), key
        for number, version in enumerate(versions):
            home = folder if number == 0 else folder / "archive" / version["version"]
            found = {
                "shared" if text.parent == home else text.parent.name: _sha(text)
                for text in [home / f"{key}.md", *home.glob(f"??-??/{key}.md")]
            }
            assert version["sha256"] == found, f"{key} {version['version']}: give it a new version"
            assert version["changes"]
        # The text itself says which version it is.
        assert f"Version {dates[0]}" in (folder / f"{key}.md").read_text("utf-8"), key


def test_only_a_change_that_matters_asks_again(monkeypatch: pytest.MonkeyPatch) -> None:
    listed = {
        "privacy": [
            PolicyVersion("2027-02-01", False, "Wording."),
            PolicyVersion("2027-01-01", True, "A new use."),
            PolicyVersion("2026-12-23", True, "First."),
        ],
        "support": [PolicyVersion("2026-12-23", True, "First.")],
    }
    monkeypatch.setattr(notices, "policy_versions", lambda: listed)
    old = {"privacy": "2026-12-23", "support": "2026-12-23"}
    assert notices.changed_since(old) == ["privacy"]
    assert notices.changed_since({**old, "privacy": "2027-01-01"}) == []
    # Never shown (an answer from before versions), or recorded by a newer deployment.
    assert notices.changed_since({}) == []
    assert notices.changed_since({"privacy": "2030-01-01"}) == []


def test_an_earlier_version_stays_readable() -> None:
    notices.policy_versions.cache_clear()
    now = notices.policy_text("recording", None, "en-IN")
    before = notices.policy_text("recording", "2026-10-09", "en-IN")
    assert now is not None and before is not None
    assert now.version == notices.current_versions()["recording"] != before.version
    assert now.body != before.body
    assert notices.policy_text("recording", "1999-01-01", "en-IN") is None
    assert notices.policy_text("../README", None, "en-IN") is None
