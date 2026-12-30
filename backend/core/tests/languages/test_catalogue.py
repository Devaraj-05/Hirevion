"""What a candidate reads around an interview that isn't in English (ADR-0161): the rules, the
consent notice and the app itself are there whole, and say what the English says."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from hirevion_core.interview_languages import DEFAULT, PACKS
from hirevion_core.interview_languages.sheet import sheet
from hirevion_core.interview_session.briefing import (
    NOTICE_VERSION,
    instructions_for,
    notice_rights,
    notice_text,
)
from hirevion_core.interview_session.briefing import PACKS as NOTICES
from hirevion_core.locales import DEFAULT_LOCALE, INTERVIEW_LOCALES, resolve_interview_locale

REPO = next(
    p for p in Path(__file__).resolve().parents if (p / "MASTER_IMPLEMENTATION_PLAN.md").exists()
)
OTHERS = [pack for pack in PACKS.values() if pack.code != DEFAULT]
APP = "ai-interviewer-desktop/src/i18n/{locale}.json"


def texts(tree: Any, prefix: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(tree, str):
        yield prefix, tree
        return
    for key, inner in tree.items() if isinstance(tree, dict) else enumerate(tree):
        yield from texts(inner, f"{prefix}.{key}" if prefix else str(key))


def app(locale: str) -> dict[str, str]:
    return dict(texts(json.loads((REPO / APP.format(locale=locale)).read_text("utf-8"))))


@pytest.mark.parametrize("pack", OTHERS, ids=lambda pack: pack.code)
def test_the_rules_and_the_notice_are_whole_and_in_the_language(pack: Any) -> None:
    ours, english = dict(texts(NOTICES[pack.locale])), dict(texts(NOTICES[DEFAULT_LOCALE]))
    assert ours.keys() == english.keys()
    for key, text in ours.items():
        assert pack.written_in(text), key
        assert set(re.findall(r"\{\w+\}", text)) == set(re.findall(r"\{\w+\}", english[key])), key
    assert len(instructions_for(pack.locale)) == len(instructions_for(DEFAULT_LOCALE))
    assert notice_text("camera", pack.locale) != notice_text("camera", DEFAULT_LOCALE)
    assert any(
        "help@acme.example" in said for said in notice_rights(pack.locale, "help@acme.example")
    )


@pytest.mark.parametrize("pack", OTHERS, ids=lambda pack: pack.code)
def test_the_app_has_every_text_in_the_language(pack: Any) -> None:
    ours, english = app(pack.locale), app(DEFAULT_LOCALE)
    assert ours.keys() == english.keys(), sorted(ours.keys() ^ english.keys())[:10]
    untranslated = [key for key, text in ours.items() if text == english[key]]
    # Names, and lines made only of names.
    assert set(untranslated) <= {
        "app.name",
        "app.wordmark",
        "checks.names.webview2",
        "interview.barTitle",
    }, untranslated


def test_an_interview_s_language_is_no_language_of_the_product() -> None:
    """The recruiters' website, the emails and the policies have their own list (`LOCALES`)."""
    assert {pack.locale for pack in OTHERS} <= set(INTERVIEW_LOCALES)
    for pack in OTHERS:
        assert resolve_interview_locale(pack.locale) == pack.locale


# What a candidate is asked in these languages, by the version consents are given to
# (`test_locale_packs` holds the product's own languages). A change of meaning needs a new
# NOTICE_VERSION and a new pin; a correction of the wording alone needs only the pin.
PINS = {"2026-12-24": {"hi-IN": "e695cdcffeea17433da71e231dedc1a8baf8b550c5570f9804f98549156d0f2b"}}


@pytest.mark.parametrize("pack", OTHERS, ids=lambda pack: pack.code)
def test_a_change_of_the_notice_is_noticed(pack: Any) -> None:
    asked = {part: NOTICES[pack.locale][part] for part in ("notices", "groups", "rights")}
    digest = hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()
    assert PINS.get(NOTICE_VERSION, {}).get(pack.locale) == digest


def test_the_native_speaker_s_sheet_is_what_the_interviewer_says() -> None:
    written = (REPO / "docs/languages/hindi-review.md").read_text("utf-8")
    # A reviewer writes in the last column: only the sentences have to be the ones that are said.
    rows = [line.rsplit("|", 2)[0] for line in sheet("hi").splitlines() if line.startswith("| `")]
    missing = [row for row in rows if row not in written]
    assert not missing, "make the sheet again (interview_languages/sheet.py): " + missing[0]
