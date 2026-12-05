"""Readers for the other common document formats (C8-23; ADR-0080): Word 97-2003 (`.doc`), RTF,
OpenDocument text (`.odt`) and HTML. Like the PDF and DOCX readers (`documents.text`), each
returns the visible text and keeps text a reader can't see apart, since that is how resumes
smuggle instructions to AI screeners (master plan §3.2(3)). Only text is ever read: macros,
embedded objects, links and scripts are never run or followed. Anything that can't be read is
`DocumentRejected("unreadable")`.
"""

from __future__ import annotations

import re
import struct
import zipfile
from bisect import bisect_right
from collections.abc import Iterator
from html.parser import HTMLParser
from io import BytesIO
from typing import Any

import olefile
from charset_normalizer import from_bytes
from lxml import etree

from hirevion_core.documents.files import DocumentRejected, inflation_check
from hirevion_core.documents.text import ExtractedText

# Text longer than this is not a resume or a job description.
MAX_CHARACTERS = 2_000_000


def _unreadable(error: BaseException | None = None) -> DocumentRejected:
    rejected = DocumentRejected("unreadable")
    if error is not None:
        rejected.__cause__ = error
    return rejected


def _lines(text: str) -> str:
    """Each line without trailing blanks, and at most one empty line in a row."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip("\n")


# Word 97-2003 (MS-DOC)

_FIB_IDENT = 0xA5EC
_ENCRYPTED, _TABLE_1, _OBFUSCATED = 0x0100, 0x0200, 0x8000
_COMPRESSED = 0x40000000
_FC_CLX, _FC_CHPX = 33, 12  # their pairs' positions in FibRgFcLcb97
# Character properties that keep a run off the page: vanished, special-vanished, and deleted
# with tracked changes. A size under 3 points is checked separately (sprmCHps, half-points).
_HIDING_SPRMS = frozenset({0x083C, 0x0818, 0x0800})
_SPRM_SIZE = 0x4A43
_OPERAND = {0: 1, 1: 1, 2: 2, 3: 4, 4: 2, 5: 2, 7: 3}
_WORD_SPECIALS = str.maketrans(
    {
        "\r": "\n",  # paragraph
        "\x0b": "\n",  # line break
        "\x0c": "\n",  # page or section break
        "\x0e": "\n",  # column break
        "\x1e": "-",  # non-breaking hyphen
        "\x1f": "",  # optional hyphen
        "\x01": "",  # picture
        "\x02": "",  # footnote reference
        "\x05": "",  # comment reference
        "\x08": "",  # drawn object
        "\xa0": " ",
    }
)


def _u16(data: bytes, at: int) -> int:
    return int(struct.unpack_from("<H", data, at)[0])


def _u32(data: bytes, at: int) -> int:
    return int(struct.unpack_from("<I", data, at)[0])


def _pieces(word: bytes, clx: bytes) -> Iterator[tuple[int, bool, int]]:
    """The piece table: each piece's start in the WordDocument stream, whether it is 8-bit, and
    its length in characters."""
    at = 0
    while at < len(clx) and clx[at] == 0x01:  # property modifiers, before the piece table
        at += 3 + struct.unpack_from("<h", clx, at + 1)[0]
    if at >= len(clx) or clx[at] != 0x02:
        raise _unreadable()
    size = _u32(clx, at + 1)
    table = clx[at + 5 : at + 5 + size]
    count = (len(table) - 4) // 12
    if count < 1 or len(table) < 4 + 12 * count:
        raise _unreadable()
    for index in range(count):
        start, end = _u32(table, 4 * index), _u32(table, 4 * index + 4)
        fc = _u32(table, 4 * (count + 1) + 8 * index + 2)
        if end < start:
            raise _unreadable()
        compressed = bool(fc & _COMPRESSED)
        offset = (fc & ~_COMPRESSED & 0x3FFFFFFF) // (2 if compressed else 1)
        yield offset, compressed, end - start


def _run_hidden(grpprl: bytes) -> bool:
    at = 0
    while at + 2 <= len(grpprl):
        sprm = _u16(grpprl, at)
        at += 2
        spra = sprm >> 13
        if spra == 6:  # variable: the first byte says how long
            if at >= len(grpprl):
                break
            size = 1 + grpprl[at]
        else:
            size = _OPERAND[spra]
        operand = grpprl[at : at + size]
        if sprm in _HIDING_SPRMS and operand and operand[0] in (0x01, 0x81):
            return True
        if sprm == _SPRM_SIZE and len(operand) == 2 and _u16(operand, 0) < 6:
            return True
        at += size
    return False


def _hidden_runs(word: bytes, table: bytes, plc_at: int, plc_size: int) -> list[tuple[int, int]]:
    """The byte ranges of the WordDocument stream whose characters are hidden, from the
    character property pages (PlcBteChpx and its FKPs)."""
    if plc_size < 8:
        return []
    plc = table[plc_at : plc_at + plc_size]
    pages = (len(plc) - 4) // 8
    hidden: list[tuple[int, int]] = []
    for index in range(pages):
        page_number = _u32(plc, 4 * (pages + 1) + 4 * index) & 0x3FFFFF
        page = word[page_number * 512 : page_number * 512 + 512]
        if len(page) < 512:
            raise _unreadable()
        runs = page[511]
        for run in range(runs):
            start, end = _u32(page, 4 * run), _u32(page, 4 * run + 4)
            offset = page[4 * (runs + 1) + run] * 2
            if offset and offset < 511:
                size = page[offset]
                if _run_hidden(page[offset + 1 : offset + 1 + size]):
                    hidden.append((start, end))
    return sorted(hidden)


def _without_field_codes(characters: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
    """A field shows its result, not its code: `{CODE|RESULT}` (0x13, 0x14, 0x15) keeps only
    RESULT, and fields nest."""
    kept: list[tuple[str, bool]] = []
    stack: list[bool] = []  # per open field: whether its result has begun
    for character, hidden in characters:
        if character == "\x13":
            stack.append(False)
        elif character == "\x14" and stack:
            stack[-1] = True
        elif character == "\x15" and stack:
            stack.pop()
        elif all(stack):
            kept.append((character, hidden))
    return kept


def read_doc(data: bytes) -> ExtractedText:
    try:
        with olefile.OleFileIO(data) as compound:
            if compound.exists("EncryptedPackage") or not compound.exists("WordDocument"):
                raise _unreadable()
            word = compound.openstream("WordDocument").read()
            if len(word) < 0x200 or _u16(word, 0) != _FIB_IDENT:
                raise _unreadable()
            flags = _u16(word, 10)
            if flags & (_ENCRYPTED | _OBFUSCATED):
                raise _unreadable()
            table_name = "1Table" if flags & _TABLE_1 else "0Table"
            if not compound.exists(table_name):
                raise _unreadable()
            table = compound.openstream(table_name).read()
            metadata = _ole_metadata(compound)
    except DocumentRejected:
        raise
    except Exception as error:  # olefile raises whatever a damaged file trips it on
        raise _unreadable(error) from error
    try:
        words = 34 + _u16(word, 32) * 2
        longs = words + 2
        pairs = longs + _u16(word, words) * 4
        blob = pairs + 2
        if _u16(word, pairs) <= _FC_CLX:
            raise _unreadable()
        clx_at, clx_size = _u32(word, blob + 8 * _FC_CLX), _u32(word, blob + 8 * _FC_CLX + 4)
        chpx_at, chpx_size = _u32(word, blob + 8 * _FC_CHPX), _u32(word, blob + 8 * _FC_CHPX + 4)
        clx = table[clx_at : clx_at + clx_size]
        hidden_runs = _hidden_runs(word, table, chpx_at, chpx_size)
        starts = [start for start, _ in hidden_runs]

        def hidden_at(position: int) -> bool:
            index = bisect_right(starts, position) - 1
            return index >= 0 and hidden_runs[index][0] <= position < hidden_runs[index][1]

        characters: list[tuple[str, bool]] = []
        for offset, compressed, count in _pieces(word, clx):
            if len(characters) + count > MAX_CHARACTERS:
                raise _unreadable()
            width = 1 if compressed else 2
            raw = word[offset : offset + count * width]
            if len(raw) != count * width:
                raise _unreadable()
            text = (
                raw.decode("cp1252", errors="replace")
                if compressed
                else raw.decode("utf-16-le", errors="replace")
            )
            characters += [
                (character, hidden_at(offset + i * width)) for i, character in enumerate(text)
            ]
    except DocumentRejected:
        raise
    except (struct.error, IndexError, KeyError, ValueError) as error:
        raise _unreadable(error) from error
    characters = _without_field_codes(characters)
    shown = "".join(c for c, hidden in characters if not hidden).replace("\x07\x07", "\x07\r")
    secret = "".join(c if hidden else "\0" for c, hidden in characters)
    visible = _lines(shown.replace("\x07", "\t").translate(_WORD_SPECIALS))
    hidden_parts = [
        _lines(part.replace("\x07", "\t").translate(_WORD_SPECIALS)) for part in secret.split("\0")
    ]
    hidden = "\n".join(part for part in hidden_parts if part)
    return ExtractedText(visible, 1, (visible,), hidden, metadata)


def _ole_metadata(compound: Any) -> dict[str, str]:
    try:
        meta = compound.get_metadata()
    except Exception:
        return {}
    found: dict[str, str] = {}
    for key, attribute in (
        ("Title", "title"),
        ("Subject", "subject"),
        ("Keywords", "keywords"),
        ("Author", "author"),
    ):
        value = getattr(meta, attribute, None)
        if isinstance(value, bytes):
            value = value.decode("cp1252", errors="replace")
        if isinstance(value, str) and value.strip():
            found[key] = value.strip()
    return found


# RTF

# Groups whose content is never text on the page.
_RTF_SKIPPED = frozenset(
    {
        "fonttbl",
        "colortbl",
        "stylesheet",
        "info",
        "pict",
        "object",
        "objdata",
        "themedata",
        "colorschememapping",
        "datastore",
        "latentstyles",
        "listtable",
        "listoverridetable",
        "rsidtbl",
        "generator",
        "xmlnstbl",
        "mmathPr",
        "pgdsctbl",
        "filetbl",
        "revtbl",
        "fldinst",
        "bkmkstart",
        "bkmkend",
        "nonshppict",
        "shpinst",
        "header",
        "footer",
        "headerl",
        "headerr",
        "headerf",
        "footerl",
        "footerr",
        "footerf",
        "footnote",
        "annotation",
        "atnid",
        "atnauthor",
    }
)
_RTF_TEXT = {
    "par": "\n",
    "line": "\n",
    "sect": "\n",
    "page": "\n",
    "row": "\n",
    "tab": "\t",
    "cell": "\t",
    "emdash": "\N{EM DASH}",
    "endash": "\N{EN DASH}",
    "bullet": "\N{BULLET}",
    "lquote": "\N{LEFT SINGLE QUOTATION MARK}",
    "rquote": "\N{RIGHT SINGLE QUOTATION MARK}",
    "ldblquote": "\N{LEFT DOUBLE QUOTATION MARK}",
    "rdblquote": "\N{RIGHT DOUBLE QUOTATION MARK}",
}
_RTF_SYMBOLS = {"~": " ", "-": "", "_": "-", "\\": "\\", "{": "{", "}": "}"}
_RTF_TOKEN = re.compile(
    r"\\([a-zA-Z]{1,32})(-?\d{1,10})? ?|\\'([0-9a-fA-F]{2})|\\(.)|([{}])|[\r\n]+|([^\\{}\r\n]+)",
    re.DOTALL,
)


class _RtfGroup:
    __slots__ = ("hidden", "skip", "uc")

    def __init__(self, skip: bool = False, hidden: bool = False, uc: int = 1) -> None:
        self.skip, self.hidden, self.uc = skip, hidden, uc


def read_rtf(data: bytes) -> ExtractedText:
    if not data.startswith(b"{\\rtf"):
        raise _unreadable()
    source = data.decode("latin-1")
    codepage = "cp1252"
    stack = [_RtfGroup()]
    shown: list[str] = []
    secret: list[str] = []
    pending: bytearray = bytearray()
    fallback = 0  # characters after a \u to skip
    first_in_group = False
    position = 0
    depth_seen = 0

    def flush() -> None:
        if pending:
            write(bytes(pending).decode(codepage, errors="replace"))
            pending.clear()

    def write(text: str) -> None:
        group = stack[-1]
        if group.skip or not text:
            return
        if group.hidden:
            secret.append(text)
        else:
            shown.append(text)
            if secret and secret[-1] != "\0":
                secret.append("\0")

    try:
        while position < len(source):
            match = _RTF_TOKEN.match(source, position)
            if match is None:
                raise _unreadable()
            position = match.end()
            word, number, hexa, symbol, brace, plain = match.groups()
            group = stack[-1]
            if hexa is not None:
                if fallback:
                    fallback -= 1
                    continue
                pending.append(int(hexa, 16))
                first_in_group = False
                continue
            flush()
            if brace == "{":
                stack.append(_RtfGroup(group.skip, group.hidden, group.uc))
                depth_seen = max(depth_seen, len(stack))
                if depth_seen > 1000:
                    raise _unreadable()
                first_in_group = True
                continue
            if brace == "}":
                if len(stack) == 1:
                    raise _unreadable()
                stack.pop()
                first_in_group = False
                fallback = 0
                continue
            if symbol is not None:
                if symbol == "*":
                    group.skip = True
                elif fallback:
                    fallback -= 1
                else:
                    write(_RTF_SYMBOLS.get(symbol, ""))
                first_in_group = False
                continue
            if word is not None:
                value = int(number) if number is not None else None
                if word == "bin" and value is not None:
                    position += max(0, value)
                elif word in _RTF_SKIPPED and (first_in_group or word == "fldinst"):
                    group.skip = True
                elif word == "ansicpg" and value is not None:
                    codepage = f"cp{value}"
                    try:
                        b"a".decode(codepage)
                    except LookupError:
                        codepage = "cp1252"
                elif word == "uc" and value is not None:
                    group.uc = max(0, value)
                elif word == "u" and value is not None:
                    write(chr(value % 65536))
                    fallback = group.uc
                elif word == "v":
                    group.hidden = value != 0
                elif word == "plain":
                    group.hidden = False
                elif word in _RTF_TEXT:
                    write(_RTF_TEXT[word])
                first_in_group = False
                continue
            if plain is not None:
                if fallback:
                    skipped = min(fallback, len(plain))
                    fallback -= skipped
                    plain = plain[skipped:]
                write(plain)
                first_in_group = False
        flush()
    except DocumentRejected:
        raise
    except (ValueError, OverflowError, LookupError) as error:
        raise _unreadable(error) from error
    visible = _lines("".join(shown))
    hidden = "\n".join(part for part in (_lines(p) for p in "".join(secret).split("\0")) if part)
    return ExtractedText(visible, 1, (visible,), hidden)


# OpenDocument text

_ODF = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "fo": "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0",
    "dc": "http://purl.org/dc/elements/1.1/",
    "meta": "urn:oasis:names:tc:opendocument:xmlns:meta:1.0",
}


def _q(prefix: str, name: str) -> str:
    return f"{{{_ODF[prefix]}}}{name}"


# Never on the page: comments, tracked deletions, and declarations.
_ODF_SKIPPED = frozenset(
    {
        _q("office", "annotation"),
        _q("office", "annotation-end"),
        _q("text", "tracked-changes"),
        _q("text", "note-body"),
        _q("text", "sequence-decls"),
        _q("text", "variable-decls"),
        _q("text", "user-field-decls"),
        _q("office", "forms"),
    }
)


def _safe_xml(data: bytes) -> Any:
    """Parsed without entities, DTDs or the network: an ODT is a file of unknown origin."""
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False
    )
    return etree.fromstring(data, parser)


def _hidden_styles(root: Any) -> set[str]:
    names: set[str] = set()
    for style in root.iter(_q("style", "style")):
        properties = style.find(_q("style", "text-properties"))
        if properties is not None and properties.get(_q("text", "display")) == "none":
            names.add(style.get(_q("style", "name")) or "")
    return names


class _OdtReader:
    def __init__(self, hidden_styles: set[str]) -> None:
        self.hidden_styles = hidden_styles
        self.secret: list[str] = []

    def styled_hidden(self, element: Any) -> bool:
        return element.get(_q("text", "style-name")) in self.hidden_styles

    def inline(self, element: Any) -> str:
        parts = [element.text or ""]
        for child in element:
            tag = child.tag
            if tag in _ODF_SKIPPED or not isinstance(tag, str):
                pass
            elif tag == _q("text", "s"):
                parts.append(" " * min(1000, int(child.get(_q("text", "c")) or 1)))
            elif tag == _q("text", "tab"):
                parts.append("\t")
            elif tag == _q("text", "line-break"):
                parts.append("\n")
            elif tag == _q("text", "hidden-text"):
                self.secret.append(child.get(_q("text", "string-value")) or "")
            elif tag == _q("text", "span") and self.styled_hidden(child):
                self.secret.append(self.inline(child))
            elif child.find(f".//{_q('text', 'p')}") is not None:
                # A frame or text box inside the paragraph: its paragraphs are lines of their own.
                parts.append("\n" + "\n".join(self.blocks(child)) + "\n")
            else:
                parts.append(self.inline(child))
            parts.append(child.tail or "")
        return "".join(parts)

    def blocks(self, element: Any) -> Iterator[str]:
        for child in element:
            tag = child.tag
            if tag in _ODF_SKIPPED or not isinstance(tag, str):
                continue
            if tag in (_q("text", "p"), _q("text", "h")):
                line = self.inline(child)
                if self.styled_hidden(child):
                    self.secret.append(line)
                else:
                    yield line
            elif tag == _q("text", "hidden-paragraph"):
                self.secret.append(self.inline(child))
            elif tag == _q("table", "table-row"):
                cells = [
                    " ".join(line.strip() for line in self.blocks(cell) if line.strip())
                    for cell in child
                    if cell.tag == _q("table", "table-cell")
                ]
                yield "\t".join(cells)
            else:
                yield from self.blocks(child)


def read_odt(data: bytes) -> ExtractedText:
    inflation_check(data, "odt")
    try:
        with zipfile.ZipFile(BytesIO(data)) as bundle:
            names = set(bundle.namelist())
            content = _safe_xml(bundle.read("content.xml"))
            styles = _safe_xml(bundle.read("styles.xml")) if "styles.xml" in names else None
            meta = _safe_xml(bundle.read("meta.xml")) if "meta.xml" in names else None
        hidden_styles = _hidden_styles(content) | (_hidden_styles(styles) if styles else set())
        reader = _OdtReader(hidden_styles)
        body = content.find(f"{_q('office', 'body')}/{_q('office', 'text')}")
        lines = list(reader.blocks(body)) if body is not None else []
    except DocumentRejected:
        raise
    except Exception as error:  # a damaged archive or XML fails in zipfile or lxml
        raise _unreadable(error) from error
    visible = _lines("\n".join(lines))
    hidden = "\n".join(part for part in (_lines(p) for p in reader.secret) if part)
    metadata: dict[str, str] = {}
    if meta is not None:
        for key, tag in (
            ("Title", _q("dc", "title")),
            ("Subject", _q("dc", "subject")),
            ("Keywords", _q("meta", "keyword")),
            ("Author", _q("dc", "creator")),
        ):
            found = meta.find(f".//{tag}")
            if found is not None and (found.text or "").strip():
                metadata[key] = (found.text or "").strip()
    return ExtractedText(visible, 1, (visible,), hidden, metadata)


# HTML

_HTML_SKIPPED = frozenset(
    {"script", "style", "template", "noscript", "head", "svg", "math", "iframe", "object"}
)
_HTML_BLOCKS = frozenset(
    {
        "address", "article", "aside", "blockquote", "body", "dd", "div", "dl", "dt",
        "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5",
        "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table",
        "tbody", "thead", "tfoot", "tr", "ul",
    }
)  # fmt: skip
_HTML_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
     "track", "wbr"}
)  # fmt: skip
_HIDING_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:\.\d+)?(?:px|pt|em|rem|%)?"
    r"\s*(?:;|$)|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)",
    re.IGNORECASE,
)
_SPACES = re.compile(r"[ \t\r\n\f]+")


class _Html(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool, bool]] = []  # (tag, skipped, hidden)
        self.shown: list[str] = []
        self.secret: list[str] = []
        self.title: list[str] = []
        self.in_title = False

    def _state(self) -> tuple[bool, bool]:
        return (
            any(skipped for _, skipped, _ in self.stack),
            any(hidden for _, _, hidden in self.stack),
        )

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self.in_title = True
        if tag == "br":
            self.shown.append("\n")
        elif tag in ("td", "th"):
            self.shown.append("\t")
        elif tag in _HTML_BLOCKS:
            self.shown.append("\n")
        if tag in _HTML_VOID:
            return
        values = dict(attrs)
        hidden = "hidden" in values or bool(_HIDING_STYLE.search(values.get("style") or ""))
        if hidden and not self._state()[1]:
            self.secret.append("\0")
        self.stack.append((tag, tag in _HTML_SKIPPED, hidden))

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag in _HTML_BLOCKS or tag in ("td", "th"):
            self.shown.append("\n" if tag in _HTML_BLOCKS else "")
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title.append(data)
            return
        skipped, hidden = self._state()
        if skipped:
            return
        text = _SPACES.sub(" ", data)
        (self.secret if hidden else self.shown).append(text)


def read_html(data: bytes) -> ExtractedText:
    try:
        source = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        best = from_bytes(data).best()
        if best is None:
            raise _unreadable() from None
        source = str(best)
    parser = _Html()
    try:
        parser.feed(source)
        parser.close()
    except Exception as error:
        raise _unreadable(error) from error
    visible = _lines("\n".join(line.strip() for line in "".join(parser.shown).split("\n")))
    hidden = "\n".join(
        part for part in (_lines(p.strip()) for p in "".join(parser.secret).split("\0")) if part
    )
    title = _SPACES.sub(" ", "".join(parser.title)).strip()
    return ExtractedText(visible, 1, (visible,), hidden, {"Title": title} if title else {})
