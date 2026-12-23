"""A resume read in another language is kept in English with its own words beside it (ADR-0136):
an item's `quote` is the translation and its `original` what the resume says. Rules, passages and
the AI read the English one; this puts the resume's words back beside whatever they quote."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from hirevion_core.documents.quotes import MIN_QUOTE_CHARACTERS, fold

_PAIRS = (("quote", "original"), ("technologies_quote", "technologies_original"))


@dataclass(frozen=True, slots=True)
class Kept:
    quote: str
    original: str | None
    """None for words that stayed as they are: English ones, or ones the AI didn't translate."""
    unsure: bool
    """The translation changed a number, or is missing."""


def kept(value: Any) -> Iterator[Kept]:
    """Every quote of a parsed profile that was translated or should have been, in its order."""
    if isinstance(value, Mapping):
        for quote, original in _PAIRS:
            unsure = quote == "quote" and value.get("translation_unsure") is True
            if value.get(quote) and (value.get(original) or unsure):
                yield Kept(str(value[quote]), value.get(original), unsure)
        for inner in value.values():
            yield from kept(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from kept(inner)


def english_text(profile: Mapping[str, Any]) -> str:
    """The English of everything the profile quotes, a line each: what a search or a rule that
    looks through the whole resume reads beside the resume's own text. Empty for one in English."""
    return "\n".join(
        dict.fromkeys(" ".join(one.quote.split()) for one in kept(profile) if one.original)
    )


class Originals:
    """The resume's own words for a quote in English."""

    def __init__(self, profile: Mapping[str, Any]) -> None:
        self._known: dict[str, Kept] = {}
        for one in kept(profile):
            self._known.setdefault(fold(one.quote), one)

    def of(self, quote: str) -> str | None:
        """The words `quote` translates, if it is a translation."""
        found = self._find(quote)
        return "\n".join(dict.fromkeys(one.original for one in found if one.original)) or None

    def _find(self, quote: str) -> list[Kept]:
        """The item `quote` is, the shortest one it is part of, or all those it runs across (a
        quote may span two lines of a job)."""
        wanted = fold(quote)
        if len(wanted) < MIN_QUOTE_CHARACTERS or not self._known:
            return []
        if wanted in self._known:
            return [self._known[wanted]]
        around = [english for english in self._known if wanted in english]
        if around:
            return [self._known[min(around, key=len)]]
        within = [
            english
            for english in self._known
            if len(english) > MIN_QUOTE_CHARACTERS and english in wanted
        ]
        return [self._known[english] for english in sorted(within, key=wanted.index)]

    def beside(self, value: Any) -> Any:
        """`value` (what a screening found) with `original` beside each `quote` that has one, and
        `translation_unsure` where its translation is in doubt."""
        if not self._known:
            return value
        if isinstance(value, Mapping):
            out = {key: self.beside(inner) for key, inner in value.items()}
            quote = out.get("quote")
            if isinstance(quote, str):
                if (original := self.of(quote)) is not None:
                    out["original"] = original
                if any(one.unsure for one in self._find(quote)):
                    out["translation_unsure"] = True
            return out
        if isinstance(value, list):
            return [self.beside(inner) for inner in value]
        return value
