"""The listening sheet (ADR-0114). Nothing here speaks: the voice is a stand-in."""

from __future__ import annotations

import json
import wave
from pathlib import Path
from typing import Any

import pytest

from hirevion_core.engine.pronunciation import FILE, terms
from hirevion_interview_agent.settings import AgentSettings
from hirevion_interview_agent.voice_check import Checked
from hirevion_interview_agent.voice_sheet import (
    AT_ONCE,
    _results,
    judge,
    kappa,
    lines,
    page,
    respell,
    speak,
    voice_of,
)


def settings_with(**given: Any) -> AgentSettings:
    keys = {"livekit_api_key": "k", "livekit_api_secret": "s", "deepgram_api_key": "d"}
    return AgentSettings(_env_file=None, **{**keys, "elevenlabs_api_key": "e", **given})  # type: ignore[call-arg]


class Voice:
    def __init__(self, failed: str | None = None) -> None:
        self.said: list[str] = []
        self.failed = failed

    async def __call__(self, settings: AgentSettings, text: str, out: Path) -> Checked:
        self.said.append(text)
        with wave.open(str(out), "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(8000)
            file.writeframes(b"\0\0" * 800)
        return Checked("ElevenLabs", "m", len(text), 0.2, 0.1, None, self.failed)


def test_every_term_is_on_the_sheet_once_in_a_sentence_that_names_it() -> None:
    sheet = lines()
    named = [term.written for line in sheet for term in line.terms]
    assert sorted(named) == sorted(term.written for term in terms())
    for line in sheet:
        assert all(term.written in line.text for term in line.terms)
        assert len(line.spoken) <= 200


async def test_only_what_changed_is_spoken_again(tmp_path: Path) -> None:
    settings, sheet, voice = settings_with(), lines()[:4], Voice()
    assert await speak(settings, sheet, tmp_path, voice) == sum(len(line.text) for line in sheet)
    assert await speak(settings, sheet, tmp_path, voice) == 0
    assert sorted(voice.said) == sorted(line.text for line in sheet)
    # Another voice is another sheet.
    aura = settings_with(hv_tts_provider="deepgram")
    assert voice_of(aura) != voice_of(settings)
    assert await speak(aura, sheet[:1], tmp_path, voice) > 0


async def test_the_backups_voice_is_never_taken_for_the_main_one(tmp_path: Path) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        await speak(settings_with(), lines()[:4], tmp_path, Voice(failed="the key was refused"))
    assert "the key was refused" in str(raised.value.exceptions[0])
    assert not list(tmp_path.iterdir())
    assert AT_ONCE < 5


def test_kappa_matches_a_hand_worked_case() -> None:
    # 10 terms: both right 6, both wrong 2, one each way. Observed 0.8; expected 0.7*0.7 + 0.3*0.3.
    one = [True] * 6 + [False] * 2 + [True, False]
    two = [True] * 6 + [False] * 2 + [False, True]
    assert kappa(one, two) == pytest.approx((0.8 - 0.58) / (1 - 0.58))
    assert kappa([True, True], [True, True]) is None
    assert kappa([], []) is None


def result(listener: str, **marks: Any) -> dict[str, Any]:
    return {
        "voice": "v",
        "listener": listener,
        "marks": {
            word.replace("_", " "): {"right": mark is True, "better": "" if mark is True else mark}
            for word, mark in marks.items()
        },
    }


def test_two_listeners_are_compared_on_what_both_marked() -> None:
    one = result("Asha", Django=True, Kafka=True, Go=" Goh ", Rust="", Swift=True)
    two = result("Ravi", Django=True, Kafka="Kaf ka", Go="", Rust="")
    verdict = judge([one, two])
    assert (verdict.marked, verdict.right) == (4, 1)
    assert verdict.wrong == ("Go", "Rust") and verdict.disagreed == ("Kafka",)
    assert verdict.agreement == 0.75
    # One listener's word against the other's changes nothing.
    assert verdict.corrections == {"Go": "Goh"}
    assert not verdict.passed
    alone = judge([one])
    assert alone.agreement is None and alone.kappa is None


@pytest.mark.parametrize("second", ["asha ", "Ravi"])
def test_results_that_cannot_be_compared_are_refused(second: str) -> None:
    other = {**result(second, Django=True), "voice": "v" if second == "asha " else "another"}
    with pytest.raises(ValueError, match=r"same listener|different voices"):
        judge([result("Asha", Django=True), other])


def test_a_correction_goes_into_the_list_and_nothing_else_moves(tmp_path: Path) -> None:
    before = FILE.read_text(encoding="utf-8")
    after = respell(
        before, {"Django": "Jang oh", "Go": "Goh", "Pune": "Poo nay", "PyPI": 'Pie "P I'}
    )
    list_ = tmp_path / "list.yaml"
    list_.write_text(after, encoding="utf-8")
    old = {term.written: term for term in terms()}
    new = {term.written: term for term in terms(list_)}
    assert old.keys() == new.keys()
    changed = {word: new[word].spoken for word in new if new[word] != old[word]}
    assert changed == {"Django": "Jang oh", "Go": "Goh", "Pune": "Poo nay", "PyPI": 'Pie "P I'}
    assert new["Go"].exact and new["Pune"].exact
    assert [line for line in before.splitlines() if line.startswith("#")] == [
        line for line in after.splitlines() if line.startswith("#")
    ]


def test_the_results_are_reported_and_applied(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = []
    for one in (result("Asha", Django="Jang oh"), result("Ravi", Django="")):
        files.append(tmp_path / f"{one['listener']}.json")
        files[-1].write_text(json.dumps(one), encoding="utf-8")
    list_ = tmp_path / "list.yaml"
    list_.write_text(FILE.read_text(encoding="utf-8"), encoding="utf-8")
    assert _results(files, apply=True, file=list_) == 1
    assert "Changed: Django (Jang oh)" in capsys.readouterr().out
    assert {t.written: t.spoken for t in terms(list_)}["Django"] == "Jang oh"


async def test_a_listener_marks_the_page_and_saves_the_results(tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    settings, sheet = settings_with(), lines()[:2]
    await speak(settings, sheet, tmp_path, Voice())
    (tmp_path / "voice.html").write_text(page(sheet, voice_of(settings)), encoding="utf-8")
    word, other = sheet[0].terms[0].written, sheet[0].terms[1].written
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        tab = await browser.new_page()
        errors: list[str] = []
        tab.on("pageerror", lambda error: errors.append(str(error)))
        await tab.goto((tmp_path / "voice.html").as_uri())
        await tab.get_by_role("button", name=f"Play: {sheet[0].text}").click()
        await tab.get_by_role("button", name="Save results").click()
        assert await tab.get_by_role("status").nth(1).inner_text() == "Type your name first."
        await tab.get_by_label("Your name").fill("Asha")
        await tab.get_by_role("group", name=word, exact=True).get_by_label("Right").check()
        row = tab.get_by_role("group", name=other, exact=True)
        await row.get_by_label("Wrong").check()
        await row.get_by_label("Should sound like").fill("see plus")
        # What was marked is still there after a reload.
        await tab.reload()
        assert await tab.get_by_text("2 of 6 words marked").is_visible()
        async with tab.expect_download() as saving:
            await tab.get_by_role("button", name="Save results").click()
        saved = json.loads(Path(await (await saving.value).path()).read_text(encoding="utf-8"))
        await browser.close()
    assert errors == []
    assert saved["marks"] == {
        word: {"right": True},
        other: {"right": False, "better": "see plus"},
    }
    assert judge([saved]).corrections == {other: "see plus"}
