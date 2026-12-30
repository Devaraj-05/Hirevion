"""Words in any script an interview may be held in.

Python's `\\w` leaves out the vowel signs of the Indian scripts, so "कैशिंग" would come apart into
five pieces. `LETTERS` puts the signs back, from Devanagari to Sinhala, without the full stop
those scripts share (।).
"""

from __future__ import annotations

import re

LETTERS = r"\w\u0900-\u0963\u0966-\u0dff\u200c\u200d"
_WORD = re.compile(rf"[{LETTERS}'+#.-]+")
SNIPPET_MAX = 140


def words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text) if any(c.isalnum() for c in w)]


def snippet(text: str, limit: int = SNIPPET_MAX) -> str:
    """`text` on one line, cut at a word boundary to at most `limit` characters."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    cut = flat[:limit].rsplit(" ", 1)[0].rstrip(",;:-")
    return f"{cut}…"
