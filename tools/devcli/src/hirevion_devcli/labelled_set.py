"""Your own labelled resumes (Q30; ADR-0131): the folder, the sheets people label on, and reading
them back.

    my-set/
      set.yaml                     what the people agreed to, and the jobs
      resumes/<job>/any-name.pdf   PDF, DOCX, RTF, ODT, TXT or a picture
      labels-1.csv, labels-2.csv   one for each person who labels
      label.html                   a page to fill them in with, offline

`hv label-resumes --dir my-set` writes the last two from the first two; `hv eval-screening --labels
my-set` measures the screening against them. Real resumes are personal data: the set must say how
the people agreed (`consent`), and a folder that git would take is refused."""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

CATEGORIES = ("strong", "good", "partial", "limited")
GRADES = {"strong": 3, "good": 2, "partial": 1, "limited": 0}
FILE_KINDS = {
    ".pdf": "PDF",
    ".docx": "DOCX",
    ".doc": "DOC",
    ".rtf": "RTF",
    ".odt": "ODT",
    ".txt": "text",
    ".png": "picture",
    ".jpg": "picture",
    ".jpeg": "picture",
    ".tif": "picture",
    ".tiff": "picture",
}
COLUMNS = (
    "job",
    "file",
    "category",
    "must_haves_met",
    "years",
    "skills_shown",
    "name",
    "email",
    "phone",
    "companies",
)
NONE = "-"
"""In `skills_shown` or `companies`: looked, and there are none. An empty cell wasn't labelled."""
TEMPLATE = """\
# A labelled set of real resumes. Keep this folder out of git: it holds personal data.

# How the people agreed to this use, in your words, and until when you may keep their resumes.
# The evaluation doesn't start while this is empty. With `--ai live` the resumes are sent to the
# AI vendor in your settings: say here that they agreed to that too.
consent: ""

# One entry for each folder in resumes/. The key is the folder's name.
jobs:
  backend:
    title: Backend Engineer
    experience_min: 3
    skills:
      - {name: Python, importance: required, mandatory: true}
      - {name: PostgreSQL, importance: required}
      - {name: Redis, importance: preferred}
    responsibilities:
      - Build and run REST services
"""


class SetProblem(Exception):
    """What's wrong with the folder: every problem found, so they can be put right together."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = list(problems)


@dataclass(frozen=True, slots=True)
class OwnSkill:
    name: str
    importance: str = "required"
    mandatory: bool = False


@dataclass(frozen=True, slots=True)
class OwnJob:
    key: str
    title: str
    experience_min: int
    skills: tuple[OwnSkill, ...]
    responsibilities: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OwnFile:
    job: str
    path: Path

    @property
    def key(self) -> tuple[str, str]:
        return self.job, self.path.name

    @property
    def kind(self) -> str:
        return FILE_KINDS[self.path.suffix.lower()]


@dataclass(frozen=True, slots=True)
class Label:
    """What one person says about one resume. None: they didn't say."""

    category: str | None = None
    must_haves_met: bool | None = None
    years: float | None = None
    skills: frozenset[str] | None = None
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    companies: tuple[str, ...] | None = None

    @property
    def empty(self) -> bool:
        return self == Label()


@dataclass(frozen=True, slots=True)
class OwnSet:
    directory: Path
    consent: str
    jobs: Mapping[str, OwnJob]
    files: tuple[OwnFile, ...]
    labels: tuple[Mapping[tuple[str, str], Label], ...] = field(default=())
    """One for each labeller, in the order of the files' names. The report counts the labellers
    and never names them."""


# Keeping it out of git


def would_be_committed(directory: Path) -> bool:
    """Whether the folder is inside a git repository that doesn't ignore it."""
    folder = directory.resolve()
    git = shutil.which("git")
    if git is None:
        return False
    inside = subprocess.run(  # noqa: S603
        [git, "-C", str(folder), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
        check=False,
    )
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return False
    ignored = subprocess.run(  # noqa: S603
        [git, "-C", str(folder), "check-ignore", "-q", str(folder / "set.yaml")],
        capture_output=True,
        check=False,
    )
    return ignored.returncode != 0


# Reading


def _job(key: str, raw: Any, problems: list[str]) -> OwnJob | None:
    if not isinstance(raw, dict) or not str(raw.get("title") or "").strip():
        problems.append(f"set.yaml: the job {key} needs a title")
        return None
    skills = []
    for item in raw.get("skills") or []:
        name = str(item.get("name") or "").strip() if isinstance(item, dict) else ""
        importance = str(item.get("importance") or "required") if isinstance(item, dict) else ""
        if not name or importance not in ("required", "preferred"):
            problems.append(
                f"set.yaml: each skill of {key} needs a name, and an importance of required or "
                "preferred"
            )
            continue
        skills.append(OwnSkill(name, importance, bool(item.get("mandatory"))))
    if not skills:
        problems.append(f"set.yaml: the job {key} needs at least one skill")
    try:
        years = int(raw.get("experience_min") or 0)
    except (TypeError, ValueError):
        problems.append(f"set.yaml: experience_min of {key} must be a whole number of years")
        years = 0
    return OwnJob(
        key,
        str(raw["title"]).strip(),
        years,
        tuple(skills),
        tuple(str(line).strip() for line in raw.get("responsibilities") or []),
    )


def read_set(directory: Path) -> OwnSet:
    """The jobs and the resumes, without the labels. `SetProblem` says all that's wrong."""
    problems: list[str] = []
    source = directory / "set.yaml"
    if not source.is_file():
        raise SetProblem([f"There is no set.yaml in {directory}"])
    try:
        raw = yaml.safe_load(source.read_text(encoding="utf-8-sig")) or {}
    except yaml.YAMLError as error:
        raise SetProblem([f"set.yaml can't be read: {error}"]) from error
    if not isinstance(raw, dict):
        raise SetProblem(["set.yaml needs consent and jobs"])
    jobs = {
        str(key): job
        for key, value in (raw.get("jobs") or {}).items()
        if (job := _job(str(key), value, problems)) is not None
    }
    if not raw.get("jobs"):
        problems.append("set.yaml: name at least one job")
    resumes_found: list[OwnFile] = []
    resumes = directory / "resumes"
    for folder in sorted(resumes.iterdir()) if resumes.is_dir() else []:
        if not folder.is_dir():
            problems.append(f"{folder.name} lies in resumes/ itself: put it in its job's folder")
        elif folder.name not in jobs:
            problems.append(f"resumes/{folder.name} has no job of that name in set.yaml")
        else:
            for path in sorted(folder.iterdir()):
                if path.suffix.lower() in FILE_KINDS:
                    resumes_found.append(OwnFile(folder.name, path))
                else:
                    problems.append(f"resumes/{folder.name}: {path.suffix or 'a file'} isn't read")
    if not resumes_found:
        problems.append("There are no resumes in resumes/<job>/")
    if problems:
        raise SetProblem(problems)
    return OwnSet(directory, str(raw.get("consent") or "").strip(), jobs, tuple(resumes_found))


def _listed(cell: str) -> list[str] | None:
    if not cell:
        return None
    return [] if cell == NONE else [part.strip() for part in cell.split(";") if part.strip()]


def _label(row: Mapping[str, str], job: OwnJob, where: str, problems: list[str]) -> Label:
    cell = {name: (row.get(name) or "").strip() for name in COLUMNS}
    category = cell["category"].lower() or None
    if category is not None and category not in CATEGORIES:
        problems.append(f"{where}: category is one of {', '.join(CATEGORIES)}")
    met = {"": None, "yes": True, "no": False}.get(cell["must_haves_met"].lower(), "?")
    if met == "?":
        problems.append(f"{where}: must_haves_met is yes, no or empty")
    years: float | None = None
    if cell["years"]:
        try:
            years = float(cell["years"].replace(",", "."))
        except ValueError:
            years = -1.0
        if not 0 <= years <= 70:
            problems.append(f"{where}: years is a number of years")
    names = {skill.name.casefold(): skill.name for skill in job.skills}
    shown = _listed(cell["skills_shown"])
    if shown is not None and any(name.casefold() not in names for name in shown):
        problems.append(f"{where}: skills_shown may only name the job's own skills")
        shown = None
    companies = _listed(cell["companies"])
    return Label(
        category=category if category in CATEGORIES else None,
        must_haves_met=met if isinstance(met, bool) else None,
        years=years,
        skills=None if shown is None else frozenset(names[name.casefold()] for name in shown),
        name=cell["name"] or None,
        email=cell["email"] or None,
        phone=cell["phone"] or None,
        companies=None if companies is None else tuple(companies),
    )


def read_labels(found: OwnSet) -> OwnSet:
    """The set with every filled-in sheet. Problems name the sheet and the line, not the person's
    file."""
    problems: list[str] = []
    known = {file.key for file in found.files}
    sheets: list[dict[tuple[str, str], Label]] = []
    for path in sorted(found.directory.glob("labels-*.csv")):
        labels: dict[tuple[str, str], Label] = {}
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            missing = {"job", "file", "category"} - set(reader.fieldnames or [])
            if missing:
                problems.append(f"{path.name}: there is no column {', '.join(sorted(missing))}")
                continue
            for number, row in enumerate(reader, start=2):
                where = f"{path.name}, line {number}"
                key = ((row.get("job") or "").strip(), (row.get("file") or "").strip())
                if key not in known:
                    problems.append(f"{where}: there is no such resume in resumes/")
                    continue
                if key in labels:
                    problems.append(f"{where}: this resume has a line already")
                    continue
                label = _label(row, found.jobs[key[0]], where, problems)
                if not label.empty:
                    labels[key] = label
        if labels:
            sheets.append(labels)
    if problems:
        raise SetProblem(problems)
    if not sheets:
        raise SetProblem(["No sheet has been filled in yet: see label.html"])
    return OwnSet(found.directory, found.consent, found.jobs, found.files, tuple(sheets))


# The sheets


def write_sheets(found: OwnSet, people: int) -> tuple[list[Path], int]:
    """Empty sheets for `people` labellers and the page to fill them in with. A sheet that is there
    already is kept, whatever is in it. Returns the paths written and how many were kept."""
    written, kept = [], 0
    for number in range(1, people + 1):
        path = found.directory / f"labels-{number}.csv"
        if path.exists():
            kept += 1
            continue
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(COLUMNS)
            writer.writerows([file.job, file.path.name] for file in found.files)
        written.append(path)
    page = found.directory / "label.html"
    page.write_text(sheet_page(found), encoding="utf-8", newline="\n")
    return [*written, page], kept


def sheet_page(found: OwnSet) -> str:
    """One self-contained page: it loads nothing from anywhere and sends nothing. Each resume opens
    beside its questions; the answers are saved as a CSV in the reader's downloads."""
    data = {
        "columns": COLUMNS,
        "categories": CATEGORIES,
        "jobs": {
            job.key: {
                "title": job.title,
                "years": job.experience_min,
                "skills": [
                    {"name": skill.name, "must": skill.mandatory, "importance": skill.importance}
                    for skill in job.skills
                ],
                "work": job.responsibilities,
            }
            for job in found.jobs.values()
        },
        "files": [
            {
                "job": file.job,
                "file": file.path.name,
                "shows": file.kind in ("PDF", "text", "picture"),
            }
            for file in found.files
        ],
    }
    # Inside a script element only "</" and "<!--" could end it early.
    packed = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    page = (files("hirevion_devcli") / "label_page.html").read_text(encoding="utf-8")
    return page.replace("__DATA__", packed)
