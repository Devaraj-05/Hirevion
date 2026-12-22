"""Draws pages of a resume as JPEGs: the process `documents.preview` starts for each file, so
that native code reading an untrusted file is alone with it (ADR-0106). The file comes on standard
input; `{"total", "pages": [{"number", "jpeg"}]}` goes to standard output. It imports as little as
it can, since it starts anew each time."""

from __future__ import annotations

import json
import sys
from base64 import b64encode
from contextlib import suppress
from io import BytesIO
from typing import Any

from PIL import Image

from hirevion_core.documents.raster import MAX_PIXELS, flattened

# The longest side of a page's picture: A4 at 150 dpi, sharp enough to read at full width.
MAX_SIDE = 1_754
MAX_SCALE = 150 / 72
JPEG_QUALITY = 82
MEMORY_BYTES = 1024 * 1024 * 1024
IMAGE_FORMATS = ("PNG", "JPEG", "TIFF")


def _jpeg(image: Image.Image) -> str:
    out = BytesIO()
    # A copy of the pixels alone: the file's metadata stays behind.
    picture = flattened(image, MAX_SIDE)
    picture.info = {}
    picture.save(out, "JPEG", quality=JPEG_QUALITY)
    return b64encode(out.getvalue()).decode("ascii")


def _pdf(data: bytes, first: int, count: int) -> dict[str, Any]:
    import pypdfium2 as pdfium  # slow to load, and an image has no need of it

    document = pdfium.PdfDocument(data)
    try:
        with suppress(pdfium.PdfiumError):
            document.init_forms()  # what was typed into a form's fields is part of the page
        total = len(document)
        pages = []
        for number in range(first, min(first + count, total + 1)):
            page = document[number - 1]
            longest = max(page.get_size()) or 1.0
            image = page.render(scale=min(MAX_SCALE, MAX_SIDE / longest)).to_pil()
            pages.append({"number": number, "jpeg": _jpeg(image)})
        return {"total": total, "pages": pages}
    finally:
        document.close()


def _image(data: bytes, first: int, count: int) -> dict[str, Any]:
    with Image.open(BytesIO(data), formats=IMAGE_FORMATS) as image:
        total = getattr(image, "n_frames", 1)
        pages = []
        for number in range(first, min(first + count, total + 1)):
            image.seek(number - 1)
            # The header alone tells the size: refuse before decoding a bomb.
            if image.width * image.height > MAX_PIXELS:
                raise ValueError("image too large")
            pages.append({"number": number, "jpeg": _jpeg(image.copy())})
        return {"total": total, "pages": pages}


def draw(data: bytes, kind: str, first: int, count: int) -> dict[str, Any]:
    return (_pdf if kind == "pdf" else _image)(data, first, count)


def _limit_memory() -> None:
    """Where the system can (not Windows): a file that unpacks without end fails, alone."""
    with suppress(ImportError, OSError, ValueError):
        import resource

        limit = getattr(resource, "RLIMIT_AS")  # noqa: B009  # typeshed has none on Windows
        getattr(resource, "setrlimit")(limit, (MEMORY_BYTES, MEMORY_BYTES))  # noqa: B009


def main() -> None:
    _limit_memory()
    drawn = draw(sys.stdin.buffer.read(), sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
    sys.stdout.write(json.dumps(drawn))


if __name__ == "__main__":
    main()
