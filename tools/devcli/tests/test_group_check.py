"""`hv bias-check` (audit Q150, ADR-0145): selection and scores by group, from a file."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from hirevion_devcli import cli
from hirevion_devcli.group_check import (
    UNSAID,
    Comparison,
    Group,
    NotReadable,
    Row,
    compare,
    fisher,
    markdown,
    read,
    together,
)


def person(group: str, *, selected: bool | None = None, score: float | None = None) -> Row:
    return Row({"sex": group}, "backend", selected, score)


def chosen(group: str, selected: int, people: int) -> list[Row]:
    return [person(group, selected=n < selected) for n in range(people)]


def by_name(comparison: Comparison, name: str) -> Group:
    return next(group for group in comparison.groups if group.name == name)


def written(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "groups.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_ratio_is_of_the_highest_groups_rate() -> None:
    # The example of the US guidelines: 48 of 80 against 12 of 40.
    found = compare(chosen("men", 48, 80) + chosen("women", 12, 40), "sex")
    women, men = by_name(found, "women").selection, by_name(found, "men").selection
    assert women is not None and men is not None
    assert women.rate == pytest.approx(0.30)
    assert women.ratio == pytest.approx(0.50)
    assert men.ratio == pytest.approx(1.0)
    assert women.p is not None and women.p < 0.01
    assert [group.name for group in found.look_into] == ["women"]


def test_four_fifths_exactly_is_not_flagged() -> None:
    found = compare(chosen("a", 50, 100) + chosen("b", 40, 100), "sex")
    assert found.look_into == []


def test_a_small_group_is_shown_but_nothing_is_concluded_from_it() -> None:
    found = compare(chosen("a", 50, 100) + chosen("b", 1, 12), "sex")
    assert by_name(found, "b").under_four_fifths
    assert found.look_into == []
    assert "too few to conclude" in markdown([found], 112)


def test_a_small_groups_lucky_rate_is_not_the_yardstick() -> None:
    found = compare(chosen("a", 50, 100) + chosen("b", 45, 100) + chosen("c", 6, 6), "sex")
    a = by_name(found, "a").selection
    assert a is not None and a.ratio == pytest.approx(1.0)
    assert found.look_into == []


def test_fewer_than_five_people_are_never_shown() -> None:
    found = compare(chosen("a", 50, 100) + chosen("rare", 0, 4), "sex")
    text = markdown([found], 104)
    assert "rare" not in text
    assert "1 group." in text


def test_people_who_said_nothing_are_counted_and_not_compared() -> None:
    found = compare(chosen("a", 50, 100) + chosen("b", 45, 100) + chosen(UNSAID, 5, 100), "sex")
    unsaid = by_name(found, UNSAID)
    assert unsaid.selection is not None and unsaid.selection.ratio is None
    assert found.look_into == []


def test_nobody_selected_gives_no_ratio() -> None:
    found = compare(chosen("a", 0, 40) + chosen("b", 0, 40), "sex")
    assert all(group.selection and group.selection.ratio is None for group in found.groups)


def test_a_score_gap_is_measured_inside_each_job() -> None:
    # Group b applied mostly for the job where everybody scores high. Inside each job, it is
    # five points lower.
    rows = [
        Row({"sex": group}, job, None, level + shake - (5 if group == "b" else 0))
        for job, level, count_a, count_b in (("high", 80, 20, 60), ("low", 40, 60, 20))
        for group, count in (("a", count_a), ("b", count_b))
        for shake in [(n % 5) - 2 for n in range(count)]
    ]
    b = by_name(compare(rows, "sex"), "b")
    assert b.scores is not None
    assert b.scores.mean > 60
    assert b.scores.gap < -3
    assert b.scores.high < 0
    assert b.clear_gap


def test_the_same_scores_leave_no_gap() -> None:
    rows = [person(group, score=50 + n % 20) for group in ("a", "b") for n in range(60)]
    found = compare(rows, "sex")
    assert found.look_into == []
    assert "No group with enough people stands out" in markdown([found], 120)


def test_two_columns_together_show_what_each_alone_hides() -> None:
    rows = [
        Row({"sex": sex, "age": age}, "", n < selected, None)
        for sex, age, selected in (
            ("women", "under 40", 30),
            ("women", "40 and over", 10),
            ("men", "under 40", 20),
            ("men", "40 and over", 20),
        )
        for n in range(50)
    ]
    assert compare(rows, "sex").look_into == []
    name, crossed = together(rows, ["sex", "age"])
    assert "women, 40 and over" in [group.name for group in compare(crossed, name).look_into]
    with pytest.raises(NotReadable):
        together(rows, ["sex", "shoe size"])


@pytest.mark.parametrize(
    ("counts", "expected"),
    [((3, 4, 1, 4), 0.4857), ((8, 10, 1, 10), 0.0055), ((5, 10, 5, 10), 1.0)],
)
def test_the_exact_test_gives_the_published_values(
    counts: tuple[int, int, int, int], expected: float
) -> None:
    assert fisher(*counts) == pytest.approx(expected, abs=0.0001)


@pytest.mark.parametrize(
    "column",
    ["name", "Full name", "email", "candidate_id", "phone", "date_of_birth", "id", "interview"],
)
def test_a_column_that_says_who_somebody_is_stops_the_run(tmp_path: Path, column: str) -> None:
    path = written(tmp_path, f"sex,{column},selected\nwoman,secret-value,yes\n")
    with pytest.raises(NotReadable) as raised:
        read(path)
    assert "secret-value" not in str(raised.value)


@pytest.mark.parametrize("column", ["disability", "ethnicity", "age_band", "sex", "nationality"])
def test_grouping_columns_are_not_mistaken_for_identity(tmp_path: Path, column: str) -> None:
    dimensions, rows = read(written(tmp_path, f"{column},selected\na,yes\n,no\n"))
    assert dimensions == [column]
    assert rows[1].groups[column] == UNSAID


@pytest.mark.parametrize(
    "text",
    [
        "sex\nwoman\n",
        "selected\nyes\n",
        "sex,selected\n",
        "sex,selected\nwoman,perhaps\n",
        "sex,score\nwoman,high\n",
        "sex,score\nwoman,nan\n",
        "age,selected\n" + "".join(f"{age},yes\n" for age in range(20, 40)),
    ],
)
def test_a_file_that_cannot_be_used_is_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(NotReadable):
        read(written(tmp_path, text))


def test_the_command_prints_the_figures_and_writes_only_the_report(tmp_path: Path) -> None:
    lines = ["sex,job,selected,score"]
    lines += [f"men,1,{'yes' if n < 30 else 'no'},{60 + n % 7}" for n in range(60)]
    lines += [f"women,1,{'yes' if n < 12 else 'no'},{55 + n % 7}" for n in range(60)]
    source = written(tmp_path, "\n".join(lines) + "\n")
    report = tmp_path / "report.md"
    result = CliRunner().invoke(cli.app, ["bias-check", str(source), "--report", str(report)])
    assert result.exit_code == 0, result.output
    assert "Look into: women" in report.read_text(encoding="utf-8")
    assert "Delete" in result.output
    assert sorted(path.name for path in tmp_path.iterdir()) == ["groups.csv", "report.md"]


def test_the_command_says_what_is_wrong_with_a_file(tmp_path: Path) -> None:
    source = written(tmp_path, "sex,email,selected\nwoman,a@example.test,yes\n")
    result = CliRunner().invoke(cli.app, ["bias-check", str(source)])
    assert result.exit_code == 1
    assert "email" in result.output and "a@example.test" not in result.output
