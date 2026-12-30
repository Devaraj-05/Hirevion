# ruff: noqa: E501 -- the sheet's own paragraphs, one line each
"""The sheet a native speaker checks a language with (ADR-0161): every sentence of the pack beside
its English, with room for a mark. It is made from the packs, so it can't fall behind them:

    python -m hirevion_core.interview_languages.sheet hi docs/languages/hindi-review.md
"""

from __future__ import annotations

import sys
from collections.abc import Iterator, Mapping
from dataclasses import fields
from pathlib import Path

from hirevion_core.interview_languages import DEFAULT, PACKS

_INTRO = """# {name}: a native speaker's check

An interview can be held in {name}. The sentences below are all that the interviewer says by itself (questions made for a job come from the AI model, see the last part). They were written with care but **no native speaker has checked them yet**. Until someone has, treat {name} interviews as a trial.

**Who:** someone who speaks {name} every day and works with software, so that they know which English words people really use. About an hour.

**How:** read each sentence aloud. Write `ok`, or a better sentence. Ask of each one:

1. Would a polite interviewer say it like this, aloud? Not too formal, not too familiar.
2. Is it respectful, and right for a woman and a man alike? The interviewer says nothing about itself or the candidate that depends on either.
3. Are the English words the ones that people use? Should another be English, or {name}?
4. Is anything a hint about how the last answer went? None may be.

Words in braces are filled in, such as a name, a skill or a number of minutes. Keep them as they are.

**Also to check, outside this sheet:**

- The app's texts: `ai-interviewer-desktop/src/i18n/{locale}.json`, beside `en-IN.json`. See them with `pnpm --filter @hirevion/ai-interviewer-desktop dev` and `#/gallery?state=prepare&language={code}`.
- The rules and the consent notice: `backend/core/src/hirevion_core/interview_session/packs/{locale}.json`. **A lawyer reads these too:** they are what the candidate agrees to.
- The voice, by ear: `python -m hirevion_interview_agent.voice_check --language {code}` (needs the vendors' keys and costs a few paise). Listen to the names of technologies and to numbers.
- Ten questions made for a real job in {name}: open an interview's questions as a recruiter, and compare each with its English.

Corrections go into `backend/core/src/hirevion_core/interview_languages/{code}.py`; then make this sheet again (the command is at the top of `sheet.py` beside it).

| Sentence | English | {name} | ok, or better |
|---|---|---|---|
"""


def _sentences(value: object, name: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield name, value
    elif isinstance(value, Mapping):
        for key, inner in value.items():
            yield from _sentences(inner, f"{name}.{key}")
    elif isinstance(value, tuple):
        for index, inner in enumerate(value, start=1):
            yield from _sentences(inner, f"{name} {index}")


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").split())


def sheet(code: str) -> str:
    pack, english = PACKS[code], PACKS[DEFAULT]
    rows: list[str] = []
    for field in fields(pack.phrases):
        beside = dict(_sentences(getattr(english.phrases, field.name), field.name))
        for name, text in _sentences(getattr(pack.phrases, field.name), field.name):
            rows.append(f"| `{name}` | {_cell(beside.get(name, ''))} | {_cell(text)} | |")
    intro = _INTRO.format(name=pack.name, code=code, locale=pack.locale)
    return intro + "\n".join(rows) + "\n"


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(sheet(sys.argv[1]), encoding="utf-8", newline="\n")
