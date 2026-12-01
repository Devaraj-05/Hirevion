"""The languages the platform ships (PRD §102; ADR-0062). Every pack, in every app, exists for
each of these; `tests/test_locale_packs.py` checks they all have the same keys.

Adding a language: add it here, then a pack in each place `docs/localisation.md` lists.
"""

from __future__ import annotations

LOCALES: tuple[str, ...] = ("en-IN", "en-US")
DEFAULT_LOCALE = "en-IN"


def resolve_locale(value: str | None) -> str:
    """`value` when it is a shipped language, else the default."""
    return value if value in LOCALES else DEFAULT_LOCALE
