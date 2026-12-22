"""`hv eval-gaze` and the desktop measuring it shares with `hv eval-vision` (C9). The measuring
itself is the desktop's TypeScript, tested there."""

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from hirevion_devcli import desktop_measure, gaze_eval
from hirevion_devcli.desktop_measure import NotMeasured

REPORT: dict[str, Any] = {
    "people": 2,
    "profiles": [
        {
            "profile": "typical",
            "people": 1,
            "checksPassed": 1,
            "measuredShare": 0.998,
            "medianErrorDegrees": 1.46,
            "p90ErrorDegrees": 2.72,
            "zoneError": 0.0006,
            "falseLookAwaysPer45Min": 0,
            "takenBack": 0,
            "found": 4,
            "longLooks": 4,
        },
        {
            "profile": "no eye check",
            "people": 1,
            "checksPassed": 0,
            "measuredShare": 0,
            "medianErrorDegrees": None,
            "p90ErrorDegrees": None,
            "zoneError": None,
            "falseLookAwaysPer45Min": 0,
            "takenBack": 0,
            "found": 0,
            "longLooks": 4,
        },
    ],
    "quality": [
        {"from": 0, "to": 0.1, "people": 1, "zoneError": 0.65, "worstZoneError": 0.93},
        {"from": 0.1, "to": 0.2, "people": 0, "zoneError": None, "worstZoneError": None},
    ],
    "cases": [{"minutes": 45, "falseLookAways": 0}, {"minutes": 45, "falseLookAways": 0}],
}


def test_the_report_shows_errors_false_look_aways_and_what_isnt_measured() -> None:
    text = gaze_eval.render(REPORT, at=datetime(2026, 12, 22, 10, tzinfo=UTC))
    assert "| typical | 1 of 1 | 100% | 1.5 / 2.7 | 0.1% | 0.00 | 4 of 4 |" in text
    assert "| skipped the eye check | 0 of 1 | 0% | - / - | - | 0.00 | 0 of 4 |" in text
    assert "| 0 to 0.1 | 1 | 65.0% | 93.0% |" in text
    assert "0.1 to 0.2" not in text
    assert all(limit in text for limit in gaze_eval.LIMITS)
    recorded = gaze_eval.render(REPORT, generated=False)
    assert "2 recordings" in recorded and "What this can't show" not in recorded


def fake_run(
    monkeypatch: pytest.MonkeyPatch, *, code: int = 0, answer: dict[str, Any] | None = None
) -> list[tuple[list[str], dict[str, str]]]:
    ran: list[tuple[list[str], dict[str, str]]] = []

    def run(command: list[str], *, env: dict[str, str], **_: Any) -> Any:
        ran.append((command, env))
        if answer is not None:
            Path(env["HV_GAZE_REPORT"]).write_text(json.dumps(answer), encoding="utf-8")
        return subprocess.CompletedProcess(command, code, b"it said why", b"")

    monkeypatch.setattr(desktop_measure.shutil, "which", lambda _: "pnpm")
    monkeypatch.setattr(desktop_measure.subprocess, "run", run)
    return ran


def test_the_desktops_own_code_measures(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ran = fake_run(monkeypatch, answer=REPORT)
    recording = tmp_path / "me.json"
    folder = tmp_path / "gaze"
    assert gaze_eval.measure(tmp_path, folder, people=3, recordings=recording) == REPORT
    [(command, env)] = ran
    assert command[-1] == gaze_eval.SCRIPT and "vitest" in command
    assert env["HV_GAZE_PEOPLE"] == "3" and env["HV_GAZE_INPUT"] == str(recording.resolve())


def test_an_old_answer_is_never_taken_for_a_new_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "gaze.json").write_text(json.dumps(REPORT), encoding="utf-8")
    fake_run(monkeypatch)  # it ends well, but writes nothing
    with pytest.raises(NotMeasured, match="it said why"):
        gaze_eval.measure(tmp_path, tmp_path)
    fake_run(monkeypatch, code=1, answer=REPORT)
    with pytest.raises(NotMeasured, match=r"gaze-report\.test\.mjs failed"):
        gaze_eval.measure(tmp_path, tmp_path)


def test_without_pnpm_it_says_so(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(desktop_measure.shutil, "which", lambda _: None)
    with pytest.raises(NotMeasured, match="pnpm isn't installed"):
        gaze_eval.measure(tmp_path, tmp_path)
