"""`hv eval-gaze`: how well the eye check and the gaze rules work, measured (C9).

The desktop's own code does the measuring (`ai-interviewer-desktop/src/vision/eval/gaze-eval.ts`):
generated people with a known gaze, or a consenting volunteer's recorded landmarks, go through the
eye check, the judging and the rules exactly as in an interview. Here is only the run and its
report."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .desktop_measure import measure_desktop

SCRIPT = "scripts/gaze-report.test.mjs"
PROFILES = {
    "no eye check": "skipped the eye check",
    "moves after the check": "moves the chair after the check",
    "leans after the check": "leans to one side after the check",
    "careless eye check": "clicks without looking in the check",
    "hurried eye check": "hurries through the check",
}
LIMITS = (
    "The people are generated: a face as a set of points, and eyes that jump and drift. How much "
    "the face model's points shake, and how it reads an eye, are assumptions; real eyelids, "
    "lenses, reflections and skin tones are not in them.",
    "A generated squint or a single eye is a simple shift or loss of one eye; real strabismus "
    "varies from person to person and with tiredness.",
    "Only a recording of a real person whose gaze is known says how large the errors are on a "
    "real camera (`docs/evals/recording-guide.md`).",
)


def measure(
    root: Path, folder: Path, *, people: int = 5, recordings: Path | None = None
) -> dict[str, Any]:
    """The desktop's report, as `gaze-eval.ts` writes it."""
    folder.mkdir(parents=True, exist_ok=True)
    told = folder / "gaze.json"
    environment = {"HV_GAZE_REPORT": str(told), "HV_GAZE_PEOPLE": str(people)}
    if recordings is not None:
        environment["HV_GAZE_INPUT"] = str(recordings.resolve())
    measure_desktop(root, SCRIPT, environment, told)
    report: dict[str, Any] = json.loads(told.read_text(encoding="utf-8"))
    return report


def _number(value: float | None, digits: int = 1) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def _percent(value: float | None, digits: int = 0) -> str:
    return "-" if value is None else f"{100 * value:.{digits}f}%"


def _table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    return [
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
        *("| " + " | ".join(row) + " |" for row in rows),
        "",
    ]


def render(report: dict[str, Any], *, generated: bool = True, at: datetime | None = None) -> str:
    """The report as Markdown (`docs/evals/2026-12-gaze.md`)."""
    at = at or datetime.now(UTC)
    minutes = sum(float(case["minutes"]) for case in report["cases"])
    false = sum(int(case["falseLookAways"]) for case in report["cases"])
    lines = [
        "# Eye movement, measured",
        "",
        f"- **Run:** {at:%Y-%m-%d %H:%M} UTC, `uv run hv eval-gaze`.",
        f"- **Set:** {report['people']} {'generated people' if generated else 'recordings'}, "
        f"{minutes / 60:.0f} hours of interview, through the desktop's own eye check, judging "
        "and rules.",
        f"- **False look-aways in all:** {false}. One is an event sent while the person really "
        "looked at the screen, and not taken back.",
        "- **Measured:** the share of the interview in which the app says where the person looks. "
        "The rest is *not measured*, which never counts against anyone.",
        "- **Wrong side:** how often a reading falls on the wrong side of the screen's edge.",
        "- **Long looks:** real looks away of more than 10 s, and how many were reported.",
        "",
        "## By kind of person",
        "",
    ]
    rows = [
        [
            PROFILES.get(row["profile"], row["profile"]),
            f"{row['checksPassed']} of {row['people']}",
            _percent(row["measuredShare"]),
            f"{_number(row['medianErrorDegrees'])} / {_number(row['p90ErrorDegrees'])}",
            _percent(row["zoneError"], 1),
            _number(row["falseLookAwaysPer45Min"], 2),
            f"{row['found']} of {row['longLooks']}",
        ]
        for row in report["profiles"]
    ]
    head = (
        "Person",
        "Eye check passed",
        "Measured",
        "Error in degrees, median / worst tenth",
        "Wrong side",
        "False look-aways in 45 min",
        "Long looks found",
    )
    lines += _table(head, rows)
    lines += [
        "## Why a weak eye check isn't used",
        "",
        "Every eye check gets a score from 0 to 1. Below, what the readings would have been worth "
        "had each one been used anyway:",
        "",
        *_table(
            ("Score of the check", "People", "Wrong side, mean", "Wrong side, worst"),
            [
                [
                    f"{row['from']:g} to {row['to']:g}",
                    str(row["people"]),
                    _percent(row["zoneError"], 1),
                    _percent(row["worstZoneError"], 1),
                ]
                for row in report["quality"]
                if row["people"]
            ],
        ),
    ]
    if generated:
        lines += ["## What this can't show", "", *(f"- {limit}" for limit in LIMITS), ""]
    return "\n".join(lines).rstrip("\n") + "\n"
