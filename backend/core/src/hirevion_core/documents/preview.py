"""Pictures of a resume's pages, for a recruiter to read (ADR-0106).

A resume is an untrusted upload, so its own bytes never reach the browser to be shown: a PDF or an
image is drawn here, and only the drawing (a new JPEG, with none of the file's metadata, scripts,
links or forms' actions) is sent. The other formats have no page to draw; the preview shows their
text.

PDFium and the image decoders are native code reading a hostile file. They run in a process of
their own (`documents.drawing`), which is given the file and nothing
else, none of the server's environment, so none of its secrets, and is killed when it takes too
long. A crash there is a page that can't be shown, not an API that is down.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from hirevion_core.documents.files import sniff

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 20
DRAWING = "hirevion_core.documents.drawing"
# What the drawing process is told of the server's environment.
ENVIRONMENT = ("PATH", "SYSTEMROOT")
DRAWABLE = frozenset({"pdf", "png", "jpeg", "tiff"})

# How many are drawn at once; the rest wait their turn, so previews can't take every core.
_drawing = ThreadPoolExecutor(max_workers=2, thread_name_prefix="preview")


@dataclass(frozen=True, slots=True)
class PageImage:
    number: int
    """From 1."""
    jpeg: bytes


@dataclass(frozen=True, slots=True)
class Pages:
    total: int
    """How many pages the file has, drawn or not."""
    pages: list[PageImage]


async def render(data: bytes, *, first: int, count: int) -> Pages | None:
    """`count` pages of the file from page `first`, as pictures; None when it has no pages to draw
    (a text format), or they couldn't be drawn."""
    return await asyncio.get_running_loop().run_in_executor(_drawing, _render, data, first, count)


def _render(data: bytes, first: int, count: int) -> Pages | None:
    kind = sniff(data)
    if kind not in DRAWABLE:
        return None
    environment = {name: os.environ[name] for name in ENVIRONMENT if name in os.environ}
    try:
        done = subprocess.run(  # noqa: S603 - our own module; the file is only its input
            [sys.executable, "-I", "-m", DRAWING, kind, str(first), str(count)],
            input=data,
            capture_output=True,
            env=environment,
            timeout=TIMEOUT_SECONDS,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (subprocess.TimeoutExpired, OSError) as error:
        log.warning("a resume preview was given up: %s", type(error).__name__)
        return None
    if done.returncode != 0:  # what it printed may quote the resume, so only the code is logged
        log.warning("a resume preview could not be drawn (exit %s)", done.returncode)
        return None
    drawn = json.loads(done.stdout)
    return Pages(
        drawn["total"],
        [PageImage(page["number"], b64decode(page["jpeg"])) for page in drawn["pages"]],
    )
