"""What a file really is, from its bytes (never its name), and whether to accept it."""

from __future__ import annotations

import re
import zipfile
import zlib
from io import BytesIO
from typing import Literal

import olefile
from charset_normalizer import from_bytes

FileKind = Literal["pdf", "docx", "doc", "rtf", "odt", "html", "txt", "png", "jpeg", "tiff", "zip"]

MAX_BYTES = 10 * 1024 * 1024
# What a job description or a resume may be (C8-23: "all formats"); a resume may also come as an
# entry of a ZIP. Markdown is text.
DOCUMENT_KINDS: frozenset[str] = frozenset(
    {"pdf", "docx", "doc", "rtf", "odt", "html", "txt", "png", "jpeg", "tiff"}
)
RESUME_KINDS = DOCUMENT_KINDS
OLE_SIGNATURE = bytes.fromhex("d0cf11e0a1b11ae1")
ODT_MIME = b"application/vnd.oasis.opendocument.text"
# An HTML document starts with its doctype or its html element, perhaps after a byte-order mark
# and comments.
_HTML = re.compile(
    rb"\A(?:\xef\xbb\xbf)?\s*(?:<!--.*?-->\s*)*<(?:!doctype\s+html|html[\s>])",
    re.IGNORECASE | re.DOTALL,
)
# What a Word file may inflate to, and what one PDF stream, and all of a PDF's, may. A small
# upload that expands past these is a decompression bomb, not a resume.
MAX_INFLATED = 64 * 1024 * 1024
MAX_PDF_STREAM = 64 * 1024 * 1024
MAX_PDF_INFLATED = 256 * 1024 * 1024
_PDF_STREAM = re.compile(rb"(?<!end)stream\r?\n(.*?)endstream", re.DOTALL)


class DocumentRejected(Exception):
    """A file we won't process: `code` says why (`empty`, `too-large`, `unsupported-type`,
    `unreadable`)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _zip_kind(data: bytes) -> Literal["docx", "odt", "zip"]:
    """A ZIP is a Word file, an OpenDocument text, or just an archive."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            names = set(archive.namelist())
            if "word/document.xml" in names:
                return "docx"
            if (
                {"mimetype", "content.xml"} <= names
                and archive.getinfo("mimetype").file_size < 100
                and archive.read("mimetype").strip() == ODT_MIME
            ):
                return "odt"
    except Exception:
        return "zip"
    return "zip"


def _is_word_97(data: bytes) -> bool:
    """A compound file holding a Word 97-2003 document, or an encrypted Office package (read as
    `unreadable`). Other compound files (workbooks, mail) are none of ours."""
    try:
        with olefile.OleFileIO(data) as compound:
            return bool(compound.exists("WordDocument") or compound.exists("EncryptedPackage"))
    except Exception:
        return False


def display_name(name: str) -> str | None:
    """The last part of an uploaded file's path, for showing. The stored file is named by its
    id, so this is never used as a path: it only drops directories, either slash, and control
    characters."""
    last = name.replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(char for char in last if char.isprintable()).strip()[:255] or None


def inflation_check(data: bytes, kind: str) -> None:
    """Refuses a Word file or PDF that expands to a bomb (`archive-bomb`). The sizes a ZIP states
    are the sizes it is read at, and a PDF's deflate streams are inflated with a ceiling."""
    if kind in ("docx", "odt"):
        try:
            with zipfile.ZipFile(BytesIO(data)) as bundle:
                total = sum(info.file_size for info in bundle.infolist())
        except (zipfile.BadZipFile, ValueError) as error:
            raise DocumentRejected("unreadable") from error
        if total > MAX_INFLATED:
            raise DocumentRejected("archive-bomb")
    elif kind == "pdf":
        total = 0
        for match in _PDF_STREAM.finditer(data):
            inflater = zlib.decompressobj()
            try:
                inflated = inflater.decompress(match.group(1), MAX_PDF_STREAM)
            except zlib.error:
                continue  # not deflated (an image, a font file, encrypted): nothing to expand
            if inflater.unconsumed_tail:
                raise DocumentRejected("archive-bomb")
            total += len(inflated)
            if total > MAX_PDF_INFLATED:
                raise DocumentRejected("archive-bomb")


def _is_text(data: bytes) -> bool:
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        best = from_bytes(data[:65536]).best()
        return best is not None and best.chaos < 0.1
    return True


def sniff(data: bytes) -> FileKind | None:
    """The file's type from its first bytes, or None when it's none we handle."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return _zip_kind(data)
    if data.startswith(OLE_SIGNATURE):
        return "doc" if _is_word_97(data) else None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if data.startswith(b"{\\rtf"):
        return "rtf"
    if _HTML.match(data[:4096]):
        return "html"
    if _is_text(data):
        return "txt"
    return None


def check(data: bytes, allowed: set[str], max_bytes: int = MAX_BYTES) -> FileKind:
    """The file's type, if it's one of `allowed` and not too big; otherwise `DocumentRejected`."""
    if not data:
        raise DocumentRejected("empty")
    if len(data) > max_bytes:
        raise DocumentRejected("too-large")
    kind = sniff(data)
    if kind is None or kind not in allowed:
        raise DocumentRejected("unsupported-type")
    inflation_check(data, kind)
    return kind
