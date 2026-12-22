"""Which of a document's files may be opened, and which a browser may show (PRD §13, C8-44)."""

from __future__ import annotations

from hirevion_core.models import Document

# Statuses a document reaches only after its file was scanned and found clean.
_AFTER_THE_SCAN = frozenset({"extracting", "ocr", "parsing", "parsed"})
# Why a document fails before the scan finished: the scanner was down for good.
_BEFORE_THE_SCAN = frozenset({"retries-exhausted"})
# What a browser shows without running anything in it. The type is the one the intake found in the
# file's own bytes, never what the upload claimed; anything else (HTML, SVG, Word) is saved instead.
_SHOWN = frozenset({"application/pdf", "image/jpeg", "image/png", "text/plain"})


def scanned(document: Document) -> bool:
    """Whether the file was scanned and found clean. An archive is opened, never scanned whole
    (its entries are, one by one), so only the entries can be downloaded."""
    if document.kind == "archive":
        return False
    if document.status in _AFTER_THE_SCAN:
        return True
    return document.status == "failed" and document.error_code not in _BEFORE_THE_SCAN | {None}


def can_open(document: Document) -> bool:
    """Whether the original file can be had: it was stored, and scanned and found clean."""
    return document.blob_path is not None and scanned(document)


def opens_inline(content_type: str | None) -> bool:
    """Whether a browser may show this kind of file instead of saving it."""
    return content_type in _SHOWN
