"""The resume preview's pictures of pages: made in a process of its own, from any file, and never
anything that could run (ADR-0106)."""

import subprocess
from base64 import b64decode
from collections.abc import Callable
from io import BytesIO
from typing import Any

import pytest
from PIL import Image

from hirevion_core.documents import drawing, preview


def picture(page: preview.PageImage) -> Image.Image:
    image = Image.open(BytesIO(page.jpeg))
    image.load()
    return image


async def test_a_pdfs_pages_become_pictures_a_few_at_a_time(
    make_pdf_pages: Callable[..., bytes],
) -> None:
    words = "BT /F1 24 Tf 72 700 Td (Asha Rao) Tj ET"
    data = make_pdf_pages(*[words] * 4)
    first = await preview.render(data, first=1, count=3)
    assert first is not None
    assert (first.total, [page.number for page in first.pages]) == (4, [1, 2, 3])
    shown = picture(first.pages[0])
    assert shown.format == "JPEG"
    assert max(shown.size) <= drawing.MAX_SIDE
    low, high = shown.convert("L").getextrema()
    assert int(low) < 100 and int(high) > 200  # type: ignore[arg-type]  # dark words, light page
    rest = await preview.render(data, first=4, count=3)
    assert rest is not None and [page.number for page in rest.pages] == [4]
    past = await preview.render(data, first=9, count=3)
    assert past is not None and (past.total, past.pages) == (4, [])


async def test_every_frame_of_an_image_is_a_page_redrawn_without_its_metadata() -> None:
    out = BytesIO()
    frames = [Image.new("RGB", (3000, 2000), color) for color in ("red", "blue")]
    exif = Image.Exif()
    exif[0x010E] = "SECRET-DESCRIPTION"
    frames[0].save(out, "TIFF", save_all=True, append_images=frames[1:], exif=exif)
    shown = await preview.render(out.getvalue(), first=1, count=5)
    assert shown is not None
    assert [page.number for page in shown.pages] == [1, 2]
    assert picture(shown.pages[0]).size == (drawing.MAX_SIDE, round(drawing.MAX_SIDE * 2 / 3))
    assert all(b"SECRET" not in page.jpeg for page in shown.pages)


@pytest.mark.parametrize(
    "data",
    [
        b"<!doctype html><script>alert(1)</script>",
        b"%PDF-1.7 broken beyond repair",
        b"\x89PNG\r\n\x1a\nnot a picture",
        b"Asha Rao\nPython",
        b"",
    ],
)
async def test_a_file_with_no_pages_to_draw_has_no_pictures(data: bytes) -> None:
    assert await preview.render(data, first=1, count=3) is None


async def test_a_picture_that_would_unpack_to_a_bomb_is_not_drawn() -> None:
    out = BytesIO()
    Image.new("1", (20_000, 20_000)).save(out, "PNG")
    assert await preview.render(out.getvalue(), first=1, count=1) is None


async def test_a_drawing_that_takes_too_long_or_crashes_is_given_up(
    monkeypatch: pytest.MonkeyPatch, make_pdf: Callable[..., bytes]
) -> None:
    def hangs(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("preview", preview.TIMEOUT_SECONDS)

    monkeypatch.setattr(subprocess, "run", hangs)
    assert await preview.render(make_pdf("Asha Rao"), first=1, count=1) is None

    def crashes(*args: Any, **kwargs: Any) -> Any:
        return subprocess.CompletedProcess("preview", -11, b"", b"")

    monkeypatch.setattr(subprocess, "run", crashes)
    assert await preview.render(make_pdf("Asha Rao"), first=1, count=1) is None


async def test_the_drawing_process_gets_none_of_the_servers_secrets(
    monkeypatch: pytest.MonkeyPatch, make_pdf: Callable[..., bytes]
) -> None:
    """The file is untrusted and PDFium is native code: what draws it has nothing worth taking."""
    monkeypatch.setenv("POSTGRES_APP_PASSWORD", "not-for-the-renderer")
    seen: dict[str, Any] = {}
    real = subprocess.run

    def watch(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", watch)
    assert await preview.render(make_pdf("Asha Rao"), first=1, count=1) is not None
    assert "not-for-the-renderer" not in str(seen["env"])
    assert set(seen["env"]) <= set(preview.ENVIRONMENT)
    assert seen["timeout"] == preview.TIMEOUT_SECONDS


def test_pictures_are_whole_jpegs(make_pdf: Callable[..., bytes]) -> None:
    drawn = drawing.draw(make_pdf("Asha Rao"), "pdf", 1, 1)
    assert drawn["total"] == 1
    assert b64decode(drawn["pages"][0]["jpeg"]).startswith(b"\xff\xd8\xff")
