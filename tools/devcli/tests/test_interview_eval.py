"""`hv eval-interviews`: the gate in CI, and a regressed prompt blocked (SP-10 Task 7)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from hirevion_core.ai.settings import AiSettings
from hirevion_devcli import interview_eval
from hirevion_devcli.cli import app

runner = CliRunner()
BAD_PROMPT = (
    Path(__file__).resolve().parents[3]
    / "backend"
    / "core"
    / "tests"
    / "evaluation"
    / "fixtures"
    / "bad-prompt.md"
)


def test_the_active_prompt_passes_on_the_mock_profile_with_no_keys_or_database() -> None:
    result = runner.invoke(app, ["eval-interviews"])
    assert result.exit_code == 0, result.output
    assert "Gate passed" in result.output and "evaluation-question-v2" in result.output


def test_a_regressed_prompt_fails_the_gate_with_exit_code_one(tmp_path: Path) -> None:
    report = tmp_path / "gate.md"
    result = runner.invoke(
        app, ["eval-interviews", "--prompt-file", str(BAD_PROMPT), "--report", str(report)]
    )
    assert result.exit_code == 1, result.output
    assert "BLOCKED" in result.output and "bad-prompt" in result.output
    text = report.read_text(encoding="utf-8")
    assert "**blocked**" in text and "evidence_rate" in text


def test_an_unknown_prompt_version_is_refused() -> None:
    result = runner.invoke(app, ["eval-interviews", "--prompt-version", "evaluation-question-v9"])
    assert result.exit_code == 1 and "no prompt named" in result.output


def test_live_needs_a_real_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HV_AI_PROFILE", "mock")
    result = runner.invoke(app, ["eval-interviews", "--live"])
    assert result.exit_code == 1 and "HV_AI_PROFILE is mock" in result.output


def test_the_baseline_is_only_rewritten_by_a_passing_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "baseline.json"
    monkeypatch.setattr(interview_eval, "baseline_path", lambda profile: target)
    blocked = runner.invoke(
        app, ["eval-interviews", "--prompt-file", str(BAD_PROMPT), "--update-baseline"]
    )
    assert blocked.exit_code == 1 and not target.exists()
    passing = runner.invoke(app, ["eval-interviews", "--update-baseline"])
    assert passing.exit_code == 0 and target.exists()
    committed = Path(str(interview_eval.files("hirevion_core.evaluation"))) / "eval_set"
    assert target.read_text(encoding="utf-8") == (committed / "baseline.json").read_text(
        encoding="utf-8"
    )


def test_a_live_run_always_leaves_a_dated_report_of_its_own(tmp_path: Path) -> None:
    day = datetime(2026, 12, 22, tzinfo=UTC)
    target = interview_eval.report_target(
        None, live=True, kind="interviews", root=tmp_path, today=day
    )
    assert target == tmp_path / "docs" / "evals" / "2026-12-22-interviews-live.md"
    assert interview_eval.report_target(None, live=False, kind="interviews", root=tmp_path) is None


@pytest.mark.parametrize(("held", "live"), [("mock", True), ("production", False)])
def test_a_mock_and_a_live_report_never_replace_each_other(
    tmp_path: Path, held: str, live: bool
) -> None:
    report = tmp_path / "gate.md"
    report.write_text(f"- **Run:** today, AI profile `{held}`, models `x`.\n", encoding="utf-8")
    with pytest.raises(interview_eval.NotUsable, match=r"mock report|live report"):
        interview_eval.report_target(report, live=live, kind="interviews", root=tmp_path)
    # The same kind of run may update its own.
    assert (
        interview_eval.report_target(report, live=not live, kind="interviews", root=tmp_path)
        == report
    )


def test_the_mock_run_says_it_judges_nothing(tmp_path: Path) -> None:
    report = tmp_path / "gate.md"
    result = runner.invoke(app, ["eval-interviews", "--report", str(report)])
    assert result.exit_code == 0 and "not a model's judgement" in " ".join(result.output.split())
    assert "(mock, pipeline only)" in report.read_text(encoding="utf-8")


def test_consistency_scores_the_same_interviews_several_times(tmp_path: Path) -> None:
    report = tmp_path / "consistency.md"
    result = runner.invoke(app, ["eval-consistency", "--runs", "2", "--report", str(report)])
    assert result.exit_code == 0, result.output
    assert "Consistency passed" in result.output and "2 runs each" in result.output
    text = report.read_text(encoding="utf-8")
    assert text.startswith("# Scoring consistency (mock, pipeline only)")
    assert runner.invoke(app, ["eval-consistency", "--runs", "1"]).exit_code == 2


def _agreement(interviews: int) -> dict[str, object]:
    from hirevion_core.evaluation.human_agreement import Pairs, comparison

    return {
        "minimum": {"interviews": 10, "answers": 50},
        "target_kappa": 0.6,
        "interviews": interviews,
        "scored_by_two": 0,
        "reviewers": 1,
        "open_sheets": 0,
        "human_human": comparison(Pairs(), signed=False),
        "human_ai": comparison(Pairs(), signed=True),
        "ai_as_close_as_people": None,
    }


def test_human_agreement_says_when_there_is_too_little_to_say(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = {"quiet": _agreement(0), "acme": _agreement(3)}

    async def read(slug: str | None) -> dict[str, dict[str, object]]:
        if slug == "nobody":
            raise interview_eval.NotUsable("No active organisation nobody")
        return found

    monkeypatch.setattr(interview_eval, "human_agreement", read)
    (tmp_path / "MASTER_IMPLEMENTATION_PLAN.md").write_text("# plan\n", encoding="utf-8")
    (tmp_path / ".env").write_text("POSTGRES_PASSWORD=x\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    report = tmp_path / "agreement.md"
    result = runner.invoke(app, ["eval-agreement", "--report", str(report)])
    assert result.exit_code == 0, result.output
    text = report.read_text(encoding="utf-8")
    assert text.startswith("# Human agreement: acme") and "quiet" not in text
    assert text.count("Not enough yet") == 2 and "Target weighted kappa: 0.6" in text

    del found["acme"]
    empty = runner.invoke(app, ["eval-agreement"])
    assert empty.exit_code == 0 and "Nobody has scored an interview blind yet" in empty.output
    unknown = runner.invoke(app, ["eval-agreement", "--organization", "nobody"])
    assert unknown.exit_code == 1 and "No active organisation" in unknown.output


def test_a_rerun_needs_an_interview_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "MASTER_IMPLEMENTATION_PLAN.md").write_text("# plan\n", encoding="utf-8")
    (tmp_path / ".env").write_text("POSTGRES_PASSWORD=x\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["eval-rerun", "not-an-id"])
    assert result.exit_code == 1 and "UUID" in result.output


class _Built(Exception):
    """Stops the gate once the backend is chosen."""


@pytest.mark.parametrize("provider", ["nemotron", "openrouter"])
async def test_live_scores_the_model_the_interview_route_uses(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    """The gate must certify the model that really evaluates interviews (ADR-0034)."""
    settings = AiSettings(
        profile="dev",
        interview_provider=provider,  # type: ignore[arg-type]
        openrouter_api_key=SecretStr("o-key"),
        nemotron_api_key=SecretStr("n-key"),
    )
    chosen: list[str] = []

    def build(_settings: AiSettings, _recorder: object, name: str) -> None:
        chosen.append(name)
        raise _Built

    monkeypatch.setattr(interview_eval, "load_ai_settings", lambda: settings)
    monkeypatch.setattr(interview_eval, "OpenAICompatible", build)
    with pytest.raises(_Built):
        await interview_eval.run_gate(live=True)
    assert chosen == [provider]
