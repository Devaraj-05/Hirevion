"""The files of `hv load-resumes` (audit Q31 and Q99, ADR-0132): what a thousand applicants for one
job send. Everyone is made up. Most are ordinary resumes in every format we read, one in seven
a picture or a scan; the rest is what a real inbox also holds: the same file twice, a
second version from the same person, a very long or very sharp one, and files nobody could read."""

from __future__ import annotations

import hashlib
import json
import random
import zipfile
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

from faker import Faker
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen import canvas

from .synthetic_resumes import FORMATS, Truth, _pdf, _skill_names, lines, person, render

COPIES, VERSIONS, UNREADABLE, HUGE = 0.03, 0.03, 0.02, 0.01
SCANS = ("png", "jpg", "tiff", "scanned-pdf")
ZIP_ENTRIES = 150
ZIP_BYTES = 45 * 1024 * 1024
SINGLE_SHARE = 0.4

Kind = Literal["resume", "scan", "copy", "version", "long", "sharp", "unreadable"]


@dataclass(frozen=True, slots=True)
class BulkFile:
    name: str
    kind: Kind
    person: str | None
    """The email of whom it's about; None when nobody could tell."""

    @property
    def readable(self) -> bool:
        return self.person is not None


@dataclass(frozen=True, slots=True)
class BulkSet:
    folder: Path
    files: tuple[BulkFile, ...]

    @property
    def people(self) -> int:
        return len({file.person for file in self.files if file.person})

    @property
    def readable(self) -> int:
        return sum(file.readable for file in self.files)

    @property
    def singles(self) -> tuple[BulkFile, ...]:
        return self.files[: int(len(self.files) * SINGLE_SHARE)]

    def archives(self) -> list[tuple[str, int, bytes]]:
        """The rest as ZIPs within the limits of one upload: (name, entries, bytes)."""
        out: list[tuple[str, int, bytes]] = []
        batch: list[BulkFile] = []
        size = 0

        def close() -> None:
            nonlocal batch, size
            if batch:
                packed = BytesIO()
                with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as bundle:
                    for file in batch:
                        bundle.write(self.folder / file.name, arcname=file.name)
                out.append((f"agency-{len(out) + 1}.zip", len(batch), packed.getvalue()))
            batch, size = [], 0

        for file in self.files[len(self.singles) :]:
            own = (self.folder / file.name).stat().st_size
            if len(batch) == ZIP_ENTRIES or size + own > ZIP_BYTES:
                close()
            batch.append(file)
            size += own
        close()
        return out


def _locked_pdf(text_lines: Sequence[str]) -> bytes:
    out = BytesIO()
    pdf = canvas.Canvas(out, pagesize=A4, encrypt=StandardEncryption("a password", canPrint=0))
    for number, line in enumerate(text_lines[:40]):
        pdf.drawString(50, 780 - 14 * number, line)
    pdf.save()
    return out.getvalue()


def _sharp_photo(rng: random.Random) -> bytes:
    """A page photographed by a good phone: most of ten megabytes."""
    page = Image.frombytes("L", (2600, 3500), rng.randbytes(2600 * 3500))
    out = BytesIO()
    page.save(out, "PNG", compress_level=1)
    return out.getvalue()


def _unreadable(number: int, text_lines: list[str]) -> tuple[str, bytes]:
    whole = _pdf(text_lines)
    return (
        ("cut-off.pdf", whole[: len(whole) // 3]),
        ("locked.pdf", _locked_pdf(text_lines)),
        ("blank.pdf", _pdf([" "])),
        ("damaged.docx", b"PK\x03\x04" + bytes(range(256)) * 20),
    )[number % 4]


def build(folder: Path, *, count: int = 1000, seed: int = 11) -> BulkSet:
    """Writes `count` files and `manifest.json`: for each file (by its SHA-256) who it's about, and
    a scan's text. The stand-in for the AI answers from it, as a perfect reader would."""
    rng = random.Random(seed)  # noqa: S311 (made-up data, not secrets)
    fake = Faker("en_IN")
    fake.seed_instance(seed)
    skills = _skill_names()
    folder.mkdir(parents=True, exist_ok=True)
    copies, versions = round(count * COPIES), round(count * VERSIONS)
    unreadable, huge = round(count * UNREADABLE), round(count * HUGE)
    files: list[BulkFile] = []
    manifest: dict[str, dict[str, Any]] = {}
    ordinary: list[tuple[BulkFile, Truth]] = []
    # The formats stand in groups; in this order a small set has some of each too.
    order = rng.sample(range(len(FORMATS)), len(FORMATS))

    def add(name: str, kind: Kind, data: bytes, truth: Truth | None, text: str = "") -> BulkFile:
        file = BulkFile(name, kind, truth.email if truth else None)
        (folder / name).write_bytes(data)
        files.append(file)
        if truth is not None:
            manifest[hashlib.sha256(data).hexdigest()] = {"truth": asdict(truth), "text": text}
        return file

    for index in range(count - copies - versions - unreadable):
        extra = random.Random(f"{seed}:{index}")  # noqa: S311
        number = index - index % len(order) + order[index % len(order)]
        truth = person(number, rng, fake, skills, extra)
        text_lines = lines(truth, rng)
        text = "\n".join(text_lines)
        if index < huge // 2:
            work = [f"- Kept service {number} of the platform running" for number in range(2_200)]
            add(f"long-{index + 1}.pdf", "long", _pdf([*text_lines, *work]), truth)
        elif index < huge:
            add(f"photo-{index + 1}.png", "sharp", _sharp_photo(rng), truth, text)
        else:
            scan = truth.format in SCANS
            data = render(truth, rng, text_lines)
            file = add(truth.file, "scan" if scan else "resume", data, truth, text)
            ordinary.append((file, truth))
    for number, (file, truth) in enumerate(rng.sample(ordinary, copies)):
        data = (folder / file.name).read_bytes()
        text = manifest[hashlib.sha256(data).hexdigest()]["text"]
        add(f"copy-{number + 1}-{file.name}", "copy", data, truth, text)
    for number, (_, truth) in enumerate(rng.sample(ordinary, versions)):
        newer = [*lines(truth, rng), "", f"Updated for this application, version {number + 2}"]
        add(f"new-{number + 1}-{truth.name.replace(' ', '-')}.pdf", "version", _pdf(newer), truth)
    for number in range(unreadable):
        name, data = _unreadable(number, ["Somebody", "Skills", "Python"] * 20)
        # Each its own file: the same bytes twice would be a copy.
        add(f"{number + 1}-{name}", "unreadable", data + bytes([number]), None)
    rng.shuffle(files)
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return BulkSet(folder, tuple(files))
