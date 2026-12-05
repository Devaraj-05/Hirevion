"""Synthetic office files for the reader tests (C8-23): built here, byte by byte, so the tests
carry no binary fixtures of unknown origin.

- `compound_file`: a Microsoft compound file (MS-CFB, version 3) holding streams at its root.
- `word97`: a Word 97-2003 document (MS-DOC): a FIB, the text pieces, the piece table, and
  optionally one run of hidden (vanished) text.
- `odt`: an OpenDocument text file.
"""

from __future__ import annotations

import struct
import zipfile
from io import BytesIO

SECTOR = 512
FREE, END, FAT_SECTOR, NO_STREAM = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFF
SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
TEXT_AT = 0x400  # where the text starts in the WordDocument stream, as Word writes it
FIB_FC_LCB_PAIRS = 93  # Word 97's FibRgFcLcb97


def compound_file(streams: dict[str, bytes]) -> bytes:
    """A compound file with `streams` at its root. Each stream is padded to 4 KiB, so none
    goes to the mini stream; one FAT sector and one directory sector are enough."""
    padded = {name: data.ljust(max(4096, len(data)), b"\0") for name, data in streams.items()}
    names = sorted(padded, key=lambda name: (len(name), name.upper()))
    assert len(names) <= 3, "one directory sector holds the root and three streams"
    fat = [FAT_SECTOR, END]
    starts: dict[str, int] = {}
    body = b""
    for name in names:
        data = padded[name]
        count = -(-len(data) // SECTOR)
        starts[name] = len(fat)
        fat += [len(fat) + i + 1 for i in range(count - 1)] + [END]
        body += data.ljust(count * SECTOR, b"\0")
    assert len(fat) <= SECTOR // 4, "one FAT sector covers 128 sectors"
    fat += [FREE] * (SECTOR // 4 - len(fat))

    def entry(
        name: str,
        kind: int,
        *,
        right: int = NO_STREAM,
        child: int = NO_STREAM,
        start: int = END,
        size: int = 0,
    ) -> bytes:
        encoded = name.encode("utf-16-le") + b"\0\0" if name else b""
        return (
            encoded.ljust(64, b"\0")
            + struct.pack("<HBB", len(encoded), kind, 1)
            + struct.pack("<III", NO_STREAM, right, child)
            + b"\0" * 16
            + b"\0" * 4
            + b"\0" * 16
            + struct.pack("<IQ", start, size)
        )

    directory = entry("Root Entry", 5, child=1 if names else NO_STREAM)
    for index, name in enumerate(names, start=1):
        right = index + 1 if index < len(names) else NO_STREAM
        directory += entry(name, 2, right=right, start=starts[name], size=len(padded[name]))
    while len(directory) < SECTOR:
        directory += entry("", 0)

    header = (
        SIGNATURE
        + b"\0" * 16
        + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6)
        + b"\0" * 6
        + struct.pack("<IIII", 0, 1, 1, 0)
        + struct.pack("<IIIII", 4096, END, 0, END, 0)
        + struct.pack("<I", 0)
        + struct.pack("<I", FREE) * 108
    )
    assert len(header) == SECTOR
    return header + struct.pack(f"<{SECTOR // 4}I", *fat) + directory + body


def _sprm_vanish() -> bytes:
    """A character property list turning the vanish (hidden text) property on."""
    grpprl = struct.pack("<HB", 0x083C, 1)
    return bytes([len(grpprl)]) + grpprl


def word97(
    pieces: list[tuple[str, bool]],
    *,
    hidden: tuple[int, int] | None = None,
    encrypted: bool = False,
    garbage_fib: bool = False,
) -> bytes:
    """A Word 97 document whose text is `pieces`, each (text, compressed): a compressed piece is
    stored as CP-1252 bytes, the others as UTF-16LE. `hidden` marks characters [start, end) of
    the text as vanished; it needs a single compressed piece."""
    text_bytes = b""
    cps = [0]
    pcds = b""
    for text, compressed in pieces:
        offset = TEXT_AT + len(text_bytes)
        if compressed:
            encoded = text.encode("cp1252")
            fc = (offset * 2) | 0x40000000
        else:
            encoded = text.encode("utf-16-le")
            fc = offset
        text_bytes += encoded
        cps.append(cps[-1] + len(text))
        pcds += struct.pack("<HIH", 0, fc, 0)
    plc_pcd = struct.pack(f"<{len(cps)}I", *cps) + pcds
    clx = b"\x02" + struct.pack("<I", len(plc_pcd)) + plc_pcd
    table = clx

    word = bytearray(TEXT_AT) + text_bytes
    chpx_at = chpx_size = 0
    if hidden is not None:
        assert len(pieces) == 1 and pieces[0][1], "hidden text needs one compressed piece"
        start, end = (TEXT_AT + position for position in hidden)
        last = TEXT_AT + len(text_bytes)
        # One formatted disk page (FKP) of three runs: before, hidden, after.
        page_number = -(-len(word) // SECTOR)
        word = word.ljust(page_number * SECTOR, b"\0")
        page = bytearray(SECTOR)
        bounds = [TEXT_AT, start, end, last]
        struct.pack_into("<4I", page, 0, *bounds)
        chpx = _sprm_vanish()
        chpx_offset = 256
        page[chpx_offset : chpx_offset + len(chpx)] = chpx
        page[16:19] = bytes([0, chpx_offset // 2, 0])
        page[511] = 3
        word += page
        plc = struct.pack("<2I", TEXT_AT, last) + struct.pack("<I", page_number)
        chpx_at, chpx_size = len(table), len(plc)
        table += plc

    fib = bytearray(TEXT_AT)
    struct.pack_into("<HH", fib, 0, 0xA5EC, 0x00C1)
    flags = 0x0200 | (0x0100 if encrypted else 0)  # the table stream is 1Table
    struct.pack_into("<H", fib, 10, flags)
    struct.pack_into("<H", fib, 32, 14)  # csw
    rg_lw = 34 + 14 * 2 + 2
    struct.pack_into("<H", fib, rg_lw - 2, 22)  # cslw
    struct.pack_into("<I", fib, rg_lw + 12, cps[-1])  # ccpText
    fc_lcb = rg_lw + 22 * 4
    struct.pack_into("<H", fib, fc_lcb, FIB_FC_LCB_PAIRS)
    blob = fc_lcb + 2
    struct.pack_into("<II", fib, blob + 33 * 8, 0, len(clx))  # fcClx, lcbClx
    if hidden is not None:
        struct.pack_into("<II", fib, blob + 12 * 8, chpx_at, chpx_size)  # fcPlcfBteChpx
    if garbage_fib:
        fib[0:2] = b"\x00\x00"
    word[:TEXT_AT] = fib
    return compound_file({"WordDocument": bytes(word), "1Table": table})


ODT_MIME = b"application/vnd.oasis.opendocument.text"


def odt(body: str, *, styles: str = "", mimetype: bytes = ODT_MIME) -> bytes:
    """An OpenDocument text file whose office:text holds `body` (with the usual namespaces) and
    whose automatic styles hold `styles`."""
    content = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
  xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
  xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
  xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
  xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
  office:version="1.3">
<office:automatic-styles>{styles}</office:automatic-styles>
<office:body><office:text>{body}</office:text></office:body>
</office:document-content>"""
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as bundle:
        bundle.writestr(zipfile.ZipInfo("mimetype"), mimetype)
        bundle.writestr("content.xml", content, compress_type=zipfile.ZIP_DEFLATED)
        bundle.writestr("META-INF/manifest.xml", "<manifest/>")
    return out.getvalue()
