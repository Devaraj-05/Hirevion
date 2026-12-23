"""One made-up resume in each language, saying what the English one says (audit Q105): its text,
what a perfect reader would answer about it, and a PDF whose letters are named as in a real one."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RESUMES: dict[str, dict[str, str]] = json.loads(
    (Path(__file__).parent / "data" / "resumes_in_languages.json").read_text(encoding="utf-8")
)
ORDER = (
    "name", "summary_h", "summary", "skills_h", "skills", "experience_h", "job", "dates", "duty",
    "lead", "education_h", "school", "relocate",
)  # fmt: skip


def lines_of(code: str) -> list[str]:
    return [RESUMES[code][line] for line in ORDER]


def text_of(code: str) -> str:
    return "\n".join(lines_of(code))


def answer(code: str) -> dict[str, Any]:
    """The parse: English values, each with the resume's own line, and its English."""
    own, english = RESUMES[code], RESUMES["en"]

    def quoted(line: str, **values: Any) -> dict[str, Any]:
        out = {"quote": own[line], **values}
        if code != "en":
            out["translation"] = own["latin"] if line == "name" else english[line]
        return out

    skills = [name.strip() for name in english["skills"].split(",")]
    out: dict[str, Any] = {
        "name": quoted("name", value=own["name"]),
        "summary": quoted("summary", value=english["summary"]),
        "skills": [quoted("skills", name=name) for name in skills],
        "total_experience_years": None,
        "positions": [
            quoted(
                "job",
                company="Acme Bank",
                title="Senior Backend Engineer",
                location="Pune",
                start="2019-06",
                end=None,
                current=True,
                employment_type="full_time",
                responsibilities=[
                    quoted("duty", text=english["duty"]),
                    quoted("lead", text=english["lead"]),
                ],
                achievements=[],
                technologies=["Python"],
                technologies_quote=None,
            )
        ],
        "education": [
            quoted(
                "school",
                institution="Pune University",
                degree="B.E.",
                field="Computer Science",
                start="2012",
                end="2016",
                level="bachelor",
                status="completed",
            )
        ],
    }
    if code != "en":
        out["statements"] = [quoted("relocate")]
    return out


def pdf_of(lines: list[str]) -> bytes:
    """A PDF with `lines` in a font that draws nothing and names its letters (a ToUnicode map), as
    word processors write them for every script."""
    glyphs = {char: at for at, char in enumerate(sorted(set("".join(lines))), start=1)}
    named = "\n".join(
        f"<{at:04x}> <{char.encode('utf-16-be').hex()}>" for char, at in glyphs.items()
    )
    cmap = (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /Own def "
        "/CMapType 2 def 1 begincodespacerange <0000> <ffff> endcodespacerange\n"
        + "\n".join(
            f"{len(part)} beginbfchar\n" + "\n".join(part) + "\nendbfchar"
            for part in (named.split("\n")[at : at + 100] for at in range(0, len(glyphs), 100))
        )
        + "\nendcmap end end"
    )
    drawn = "\n".join(
        f"BT /F1 11 Tf 40 {780 - 22 * at} Td <{''.join(f'{glyphs[c]:04x}' for c in line)}> Tj ET"
        for at, line in enumerate(lines)
    )

    def stream(content: str) -> str:
        return f"<< /Length {len(content)} >>\nstream\n{content}\nendstream"

    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 900 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        stream(drawn),
        "<< /Type /Font /Subtype /Type0 /BaseFont /Own /Encoding /Identity-H "
        "/DescendantFonts [6 0 R] /ToUnicode 7 0 R >>",
        "<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Own /DW 500 /FontDescriptor 8 0 R "
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>",
        stream(cmap),
        "<< /Type /FontDescriptor /FontName /Own /Flags 4 /FontBBox [0 -200 1000 900] "
        "/ItalicAngle 0 /Ascent 900 /Descent -200 /CapHeight 700 /StemV 80 >>",
    ]
    out, places = "%PDF-1.7\n", []
    for number, content in enumerate(objects, start=1):
        places.append(len(out))
        out += f"{number} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{place:010d} 00000 n \n" for place in places)
    size = len(objects) + 1
    return (
        f"{out}xref\n0 {size}\n0000000000 65535 f \n{table}"
        f"trailer << /Size {size} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF"
    ).encode("latin-1")
