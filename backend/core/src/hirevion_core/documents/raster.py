"""A picture as a reader sees it: shared by OCR (`documents.ocr`) and the resume preview
(`documents.preview`)."""

from __future__ import annotations

from PIL import Image, ImageOps

# More than this and a picture isn't decoded: a bomb, not a page.
MAX_PIXELS = 25_000_000


def flattened(image: Image.Image, max_side: int) -> Image.Image:
    """The frame turned upright as its camera says, transparency laid on white (not black),
    16-bit grays squeezed to 8, and no side longer than `max_side`."""
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba)
    if image.mode.startswith(("I", "F")):
        image = image.convert("I").point(lambda value: value / 256).convert("L")
    image.thumbnail((max_side, max_side))
    return image.convert("L" if image.mode in ("1", "L") else "RGB")
