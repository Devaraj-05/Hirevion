"""Every language pack is whole (ADR-0161), and nothing the interviewer says is written anywhere
else: a language is one file, and an interview in it never falls back to English half-way."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator, Mapping
from dataclasses import fields
from pathlib import Path
from string import Formatter
from typing import Any, get_args

import pytest

from hirevion_api.interviews.schemas import InterviewLanguage
from hirevion_core.interview_languages import CODES, DEFAULT, PACKS, LanguagePack
from hirevion_core.interview_languages.pack import Hearing, Phrases, Prompts
from hirevion_core.locales import INTERVIEW_LOCALES

SRC = next(p for p in Path(__file__).resolve().parents if p.name == "backend")
OTHERS = [pack for code, pack in PACKS.items() if code != DEFAULT]
NOT_SAID = {"language_names", "bare_terms", "number", "resume_label", "nameless", "pair"}


def sentences(pack: LanguagePack) -> Iterator[tuple[str, str]]:
    """Every text of a pack, by where it is."""

    def walk(where: str, value: Any) -> Iterator[tuple[str, str]]:
        if isinstance(value, str):
            yield where, value
        elif isinstance(value, Mapping):
            for key, one in value.items():
                yield from walk(f"{where}.{key}", one)
        elif isinstance(value, tuple):
            for one in value:
                yield from walk(where, one)

    for part in fields(Phrases):
        yield from walk(part.name, getattr(pack.phrases, part.name))


def blanks(text: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(text) if name}


def test_the_api_offers_exactly_the_languages_there_is_a_pack_for() -> None:
    assert get_args(InterviewLanguage) == CODES
    assert all(pack.locale is None or pack.locale in INTERVIEW_LOCALES for pack in PACKS.values())


@pytest.mark.parametrize("pack", OTHERS, ids=lambda pack: pack.code)
def test_a_pack_fills_the_same_blanks_as_the_english_one(pack: LanguagePack) -> None:
    english = PACKS[DEFAULT].phrases
    for part in fields(Phrases):
        ours, theirs = getattr(pack.phrases, part.name), getattr(english, part.name)
        assert type(ours) is type(theirs) or callable(ours), part.name
        if isinstance(theirs, Mapping) and part.name != "language_names":
            assert set(ours) == set(theirs), part.name
        if part.name in ("bare_terms", "number"):
            continue
        allowed: dict[str, set[str]] = {}
        for where, text in sentences(PACKS[DEFAULT]):
            allowed.setdefault(where, set()).update(blanks(text))
        for where, text in sentences(pack):
            # A blank the engine doesn't fill would stop the interview in the middle.
            assert blanks(text) <= allowed.get(where, set()), (where, text)
        break


@pytest.mark.parametrize("pack", PACKS.values(), ids=lambda pack: pack.code)
def test_every_sentence_is_there_and_in_the_language(pack: LanguagePack) -> None:
    # Said without a bridge on purpose, now and then; English has no line of its own in the email.
    silent = {where for where, text in sentences(PACKS[DEFAULT]) if not text}
    assert silent == {"same", "invitation"}
    for where, text in sentences(pack):
        if not text and where in silent and (where == "same" or pack.code == DEFAULT):
            continue
        assert text.strip(), where
        if where.split(".")[0] not in NOT_SAID and len(blanks(text)) == 0:
            assert pack.written_in(text), (where, text)
    for part in fields(Hearing):
        assert getattr(pack.hearing, part.name) is not None or part.name == "letters", part.name
    assert set(pack.phrases.language_names) >= set(CODES)


@pytest.mark.parametrize("pack", OTHERS, ids=lambda pack: pack.code)
def test_the_models_are_told_about_the_language(pack: LanguagePack) -> None:
    for part in fields(Prompts):
        assert getattr(pack.prompts, part.name).strip(), part.name
    assert pack.speech.voice_language and pack.speech.backup_voice
    assert pack.speech.hearing_language and pack.speech.backup_hearing_language


def test_hindi_never_guesses_whether_the_candidate_is_a_man_or_a_woman() -> None:
    """Verbs beside "आप" show a gender in Hindi, and nobody told the interviewer which."""
    gendered = re.compile(
        r"(?:सकते|सकती|चाहेंगे|चाहेंगी|करते|करती|करेंगे|करेंगी|रहे|रही|गए|गई|बताएँगे|बताएँगी|"
        r"चाहते|चाहती|जानते|जानती|थे|थी) (?:हैं|थे|थीं|हों|तो)?"
    )
    for where, text in sentences(PACKS["hi"]):
        for part in re.split(r"[।?,]", text):
            if re.search(r"(?:^|\s)आप(?:\s|$)", part):
                assert not gendered.search(part), (where, text)


# Nothing is said that isn't in a pack

SPOKEN = re.compile(r"^\W*[A-Z][\w']*(?: \S+){2,}.*[.?!]\W*$", re.DOTALL)
CORE = SRC / "core/src/hirevion_core"
AGENT = SRC / "interview_agent/src/hirevion_interview_agent"
SAYING = [
    *sorted((CORE / "engine").rglob("*.py")),
    CORE / "interview_session/conductor.py",
    CORE / "interview_session/live_help.py",
    CORE / "proctoring/nudges.py",
    *sorted(AGENT.glob("*.py")),
]
# English that a person or a model reads and no candidate hears.
NOT_SPOKEN = {
    "integrity.py": "notes for the reviewer beside an answer",
    "voice_check.py": "the output of a command, and its sample sentences by language",
    "voice_sheet.py": "the output of a command, and its sample sentences",
}
READ_ONLY = {
    "Submitted {} characters of {} code.",  # stands for the code in the transcript
    "You are Hirevion's interviewer. The engine writes every reply.",  # the framework asks for it
}


def english_in(path: Path) -> Iterator[tuple[int, str]]:
    """The sentences in a module that aren't its documentation, an error or a log line."""
    tree = ast.parse(path.read_text("utf-8"))
    skipped: set[int] = set()
    for node in ast.walk(tree):
        logs = (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in ("log", "logger")
        )
        if logs or isinstance(node, ast.Raise):
            skipped |= {id(part) for part in ast.walk(node)}
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skipped.add(id(node.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(
                str(part.value) if isinstance(part, ast.Constant) else "{}" for part in node.values
            )
            whole = id(node) not in skipped
            skipped |= {id(part) for part in node.values}
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text, whole = node.value, id(node) not in skipped
        else:
            continue
        if whole and SPOKEN.match(text):
            yield node.lineno, text


def test_no_sentence_the_interviewer_says_is_outside_a_pack() -> None:
    assert len(SAYING) > 25, "the engine moved: this test must follow it"
    found = [
        f"{path.name}:{line}: {text}"
        for path in SAYING
        if path.name not in NOT_SPOKEN
        for line, text in english_in(path)
        if text not in READ_ONLY
    ]
    assert not found, "\n".join(found)


def test_the_search_for_spoken_english_finds_it(tmp_path: Path) -> None:
    module = tmp_path / "engine.py"
    module.write_text(
        '"""Says nothing by itself."""\n'
        "def reply(name):\n"
        '    """Not said either, this one."""\n'
        '    log.warning("The voice broke off again.")\n'
        '    first = "Thank you for that answer."\n'
        '    return first + f"Could you say that again, {name}?"\n',
        "utf-8",
    )
    assert {text for _, text in english_in(module)} == {
        "Could you say that again, {}?",
        "Thank you for that answer.",
    }
