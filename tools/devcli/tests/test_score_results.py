"""`hv score-results` (audit Q32, ADR-0133): the figures as text."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from typer.testing import CliRunner

from hirevion_core.analytics.validity import Person, Validity, compare
from hirevion_devcli import cli, interview_eval, score_results
from hirevion_devcli.score_results import markdown

JOB = UUID(int=1)


def people(number: int) -> list[Person]:
    return [
        Person(
            JOB,
            50 + n,
            "good" if n > 19 else "partial",
            "1",
            interview=4 + n / 10,
            decision=int(n > 15),
        )
        for n in range(number)
    ]


def result(number: int) -> Validity:
    ranked = [*people(number), Person(JOB, 30, "limited", "1", turned_away_unseen=True)]
    return Validity(
        len(ranked), [compare(kind, ranked) for kind in ("interview", "decision", "work")]
    )


def test_a_link_comes_with_its_range_and_what_bends_it() -> None:
    text = markdown("acme", result(40))
    assert "**Higher resume scores went with better results.**" in text
    assert "40 people in 1 job." in text
    assert "| good | 20 | 20 | 7.0 |" in text
    assert "Left out: 1 turned away without an interview." in text
    assert "The people who judged could see the score" in text
    assert "Nothing was changed." in text


def test_few_people_give_counts_and_no_conclusion() -> None:
    text = markdown("acme", result(20))
    assert "**Too few to say: 20 people.**" in text
    assert "Rank correlation 0" not in text
    assert "4 of 20" in text
    assert "%)" not in text


def test_the_command_writes_what_it_shows_and_leaves_out_empty_organisations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []

    async def gather(organization: str | None, job: int | None) -> dict[str, Validity]:
        asked.append((organization, job))
        return {"acme": result(40), "empty": Validity(0)}

    monkeypatch.setattr(cli, "_require_env", lambda root: None)
    monkeypatch.setattr(score_results, "gather", gather)
    report = tmp_path / "scores.md"
    done = CliRunner().invoke(
        cli.app, ["score-results", "--organization", "acme", "--job", "7", "--report", str(report)]
    )
    assert done.exit_code == 0, done.output
    assert asked == [("acme", 7)]
    text = report.read_text(encoding="utf-8")
    assert "what happened later: acme" in text
    assert "empty" not in text


def test_an_unknown_organisation_is_said_plainly(monkeypatch: pytest.MonkeyPatch) -> None:
    async def gather(organization: str | None, job: int | None) -> dict[str, Validity]:
        raise interview_eval.NotUsable("There is no organisation nobody")

    monkeypatch.setattr(cli, "_require_env", lambda root: None)
    monkeypatch.setattr(score_results, "gather", gather)
    done = CliRunner().invoke(cli.app, ["score-results", "--organization", "nobody"])
    assert done.exit_code == 1
    assert "There is no organisation nobody" in done.output
