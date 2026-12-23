"""Your own labelled resumes: the folder, the sheets, and the comparison (Q30, ADR-0131)."""

import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hirevion_core.stats import wilson
from hirevion_devcli.cli import app
from hirevion_devcli.labelled_eval import (
    Found,
    Outcome,
    between_people,
    compare,
    kappa,
    markdown,
    resampled,
    tau_b,
)
from hirevion_devcli.labelled_set import (
    Label,
    OwnSet,
    SetProblem,
    read_labels,
    read_set,
    would_be_committed,
    write_sheets,
)

SET = """\
consent: They agreed in writing to a screening test, kept until June 2027.
jobs:
  backend:
    title: Backend Engineer
    experience_min: 3
    skills:
      - {name: Python, importance: required, mandatory: true}
      - {name: Redis, importance: preferred}
    responsibilities: [Run services]
"""
HEADER = "job,file,category,must_haves_met,years,skills_shown,name,email,phone,companies\n"

MakeSet = Callable[..., Path]


@pytest.fixture
def make_set(tmp_path: Path) -> MakeSet:
    def make(
        *sheets: str, settings: str = SET, names: tuple[str, ...] = ("a.pdf", "b.docx")
    ) -> Path:
        directory = tmp_path / "set"
        (directory / "resumes" / "backend").mkdir(parents=True)
        (directory / "set.yaml").write_text(settings, encoding="utf-8")
        for name in names:
            (directory / "resumes" / "backend" / name).write_bytes(b"x")
        for number, rows in enumerate(sheets, start=1):
            (directory / f"labels-{number}.csv").write_text(HEADER + rows, encoding="utf-8")
        return directory

    return make


def problems(call: Callable[[], object]) -> str:
    with pytest.raises(SetProblem) as caught:
        call()
    return "\n".join(caught.value.problems)


# The folder and the sheets


def test_a_filled_in_sheet_is_read(make_set: MakeSet) -> None:
    own = read_labels(
        read_set(
            make_set(
                'backend,a.pdf,Strong,yes,"4,5",python; REDIS,Asha Rao,,,Kite Labs; Rook\n'
                "backend,b.docx,limited,no,,-,,,,\n"
            )
        )
    )
    assert [file.kind for file in own.files] == ["PDF", "DOCX"]
    assert own.labels[0]["backend", "a.pdf"] == Label(
        "strong",
        True,
        4.5,
        frozenset({"Python", "Redis"}),
        "Asha Rao",
        None,
        None,
        ("Kite Labs", "Rook"),
    )
    # A dash says "none"; an empty cell says nothing.
    second = own.labels[0]["backend", "b.docx"]
    assert second.skills == frozenset() and second.years is None and second.companies is None


def test_everything_wrong_is_said_at_once(make_set: MakeSet) -> None:
    said = problems(
        lambda: read_labels(
            read_set(
                make_set(
                    "backend,a.pdf,great,maybe,many,Cobol,,,,\nbackend,zz.pdf,good,,,,,,,\n"
                    "backend,a.pdf,good,,,,,,,\n"
                )
            )
        )
    )
    for part in ("category is one of", "must_haves_met", "number of years", "own skills"):
        assert part in said
    assert "line 3: there is no such resume" in said and "line 4: this resume has a line" in said


def test_a_wrong_folder_is_explained(make_set: MakeSet, tmp_path: Path) -> None:
    assert "no set.yaml" in problems(lambda: read_set(tmp_path))
    directory = make_set(settings="jobs: {backend: {title: X}}", names=("a.pdf", "notes.xlsx"))
    (directory / "resumes" / "sales").mkdir()
    said = problems(lambda: read_set(directory))
    assert "at least one skill" in said and ".xlsx isn't read" in said and "resumes/sales" in said


def test_an_empty_sheet_counts_for_nobody(make_set: MakeSet) -> None:
    own = read_set(make_set())
    write_sheets(own, 2)
    assert "No sheet has been filled in" in problems(lambda: read_labels(own))


def test_the_sheets_are_made_and_a_filled_in_one_is_kept(make_set: MakeSet) -> None:
    directory = make_set("backend,a.pdf,good,,,,,,,\n")
    written, kept = write_sheets(read_set(directory), 2)
    assert [path.name for path in written] == ["labels-2.csv", "label.html"] and kept == 1
    assert "a.pdf,good" in (directory / "labels-1.csv").read_text(encoding="utf-8")
    assert "backend,b.docx" in (directory / "labels-2.csv").read_text(encoding="utf-8-sig")


def test_the_page_loads_and_sends_nothing(make_set: MakeSet) -> None:
    name = "</script><b>.pdf" if Path("/").anchor == "/" else "a'b & c.pdf"
    directory = make_set(names=(name,))
    write_sheets(read_set(directory), 1)
    page = (directory / "label.html").read_text(encoding="utf-8")
    assert not re.search(r"https?://", page) and "default-src 'none'" in page
    packed = re.search(r"const DATA = (.*);\n", page)
    assert packed is not None and "<" not in packed.group(1)
    assert json.loads(packed.group(1))["files"] == [{"job": "backend", "file": name, "shows": True}]


def test_a_folder_git_would_take_is_noticed(tmp_path: Path) -> None:
    assert not would_be_committed(tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S603, S607
    (tmp_path / "own").mkdir()
    assert would_be_committed(tmp_path / "own")
    (tmp_path / ".gitignore").write_text("own/\n")
    assert not would_be_committed(tmp_path / "own")


# The measures


def test_a_shares_interval_is_wide_for_few_and_never_certain() -> None:
    low, high = wilson(0, 10)
    assert low == 0 and high == pytest.approx(0.278, abs=0.001)
    assert wilson(50, 100) == pytest.approx((0.404, 0.596), abs=0.001)
    assert wilson(0, 0) == (0.0, 1.0)


def test_kappa_is_the_agreement_beyond_chance() -> None:
    pairs = [("strong", "strong")] * 20 + [("strong", "limited")] * 5
    pairs += [("limited", "strong")] * 10 + [("limited", "limited")] * 15
    assert kappa(pairs) == pytest.approx(0.4)  # the textbook's example
    assert kappa([("good", "good"), ("strong", "strong")]) == 1.0
    assert kappa([]) is None and kappa([("good", "good")]) is None
    near = [
        ("strong", "good"),
        ("limited", "partial"),
        ("strong", "strong"),
        ("limited", "limited"),
    ]
    far = [
        ("strong", "limited"),
        ("limited", "strong"),
        ("strong", "strong"),
        ("limited", "limited"),
    ]
    assert (kappa(near, weighted=True) or 0) > (kappa(far, weighted=True) or 0)


def test_an_interval_by_drawing_again_is_the_same_each_time() -> None:
    pairs = [("strong", "strong")] * 8 + [("good", "partial")] * 4
    first = resampled(pairs, kappa)
    assert first == resampled(pairs, kappa)
    assert first[0] <= (kappa(pairs) or 0) <= first[1]


def test_two_orders_with_shared_grades_are_compared() -> None:
    assert tau_b([(3, -1), (2, -2), (0, -3)]) == 1.0
    assert tau_b([(0, -1), (2, -2), (3, -3)]) == -1.0
    assert tau_b([(1, -1), (1, -2)]) is None  # one grade only: no order to compare
    assert tau_b([(3, -1), (3, -2), (0, -3)]) == pytest.approx(0.816, abs=0.001)


# The comparison and the report


def outcome(own: OwnSet, *, accuracy: bool = True) -> Outcome:
    from collections import Counter
    from decimal import Decimal

    def tool(name: str, category: str, eligibility: str, rank: int, shown: bool) -> Found:
        return Found(
            "backend",
            "PDF",
            True,
            category,
            eligibility,
            rank,
            [{"name": "Python", "status": "match" if shown else "missing"}],
            3.0,
            {"name": {"value": name}, "positions": [{"company": "Kite Labs"}]},
            2.0,
        )

    found = {
        ("backend", "a.pdf"): tool("Asha Rao", "partial", "fail", 2, False),
        ("backend", "b.docx"): tool("Ravi Nair", "strong", "pass", 1, True),
    }
    return Outcome(
        accuracy,
        "dev",
        "a-model",
        2,
        1,
        found,
        [compare(sheet, found, own.jobs) for sheet in own.labels],
        between_people(own.labels),
        60.0,
        Decimal("0.01"),
        Counter(),
    )


SHEETS = (
    "backend,a.pdf,strong,yes,5,Python,Asha Rao,,,Kite Labs\nbackend,b.docx,limited,no,3,-,,,,\n",
    "backend,a.pdf,good,yes,,,,,,\nbackend,b.docx,limited,,,,,,,\n",
)


def test_the_tool_is_compared_with_each_person(make_set: MakeSet) -> None:
    result = outcome(read_labels(read_set(make_set(*SHEETS))))
    first, second = result.compared
    assert first.qualified_turned_away == (1, 1) and first.unqualified_let_through == (1, 1)
    assert first.agreed == 0 and first.tau() == -1.0
    assert (first.skills.tp, first.skills.fp, first.skills.fn) == (0, 1, 1)
    assert first.year_errors == [2.0, 0.0]
    assert first.reading["name"].f1 == 1.0 and first.reading["companies"].f1 == 1.0
    assert second.unqualified_let_through == (0, 0) and second.reading == {}
    assert result.people == [(1, 2, [("strong", "good"), ("limited", "limited")])]


def test_the_report_puts_the_dangerous_mistake_first_and_names_nobody(make_set: MakeSet) -> None:
    text = markdown(outcome(read_labels(read_set(make_set(*SHEETS)))))
    assert text.index("Qualified, and the tool says not") < text.index("The same category")
    assert "1 of 1 (100%; 95% between 21% and 100%)" in text and "Too few" in text
    for personal in ("Asha", "Ravi", "a.pdf", "Kite", "labels-1"):
        assert personal not in text


def test_a_stand_ins_result_is_never_called_accuracy(make_set: MakeSet) -> None:
    text = markdown(outcome(read_labels(read_set(make_set(*SHEETS))), accuracy=False))
    assert text.startswith("# Screening: a trial of the tool")
    assert "This is not an accuracy result" in text


# The commands


def test_the_first_run_writes_a_set_to_fill_in(tmp_path: Path) -> None:
    directory = tmp_path / "mine"
    first = CliRunner().invoke(app, ["label-resumes", "--dir", str(directory)])
    assert first.exit_code == 0 and (directory / "set.yaml").exists()
    second = CliRunner().invoke(app, ["label-resumes", "--dir", str(directory)])
    assert second.exit_code == 1 and "no resumes" in second.output
    (directory / "resumes" / "backend" / "a.pdf").write_bytes(b"x")
    third = CliRunner().invoke(app, ["label-resumes", "--dir", str(directory), "--people", "1"])
    assert third.exit_code == 0 and (directory / "label.html").exists()


def test_without_consent_nothing_runs(make_set: MakeSet, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hirevion_devcli.cli._require_env", lambda _root: None)
    directory = make_set(
        "backend,a.pdf,good,,,,,,,\n",
        settings=SET.replace(
            "They agreed in writing to a screening test, kept until June 2027.", '""'
        ),
    )
    done = CliRunner().invoke(app, ["eval-screening", "--labels", str(directory)])
    assert done.exit_code == 1 and "consent" in done.output
