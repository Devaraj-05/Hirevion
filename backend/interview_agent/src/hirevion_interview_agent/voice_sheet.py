"""The listening sheet: does the interviewer's voice say our technical terms right (ADR-0114)?

    uv run hv voice-sheet                    # how many characters it would take; nothing is spoken
    uv run hv voice-sheet --yes              # speaks them, and writes the page to listen with
    uv run hv voice-sheet --backup --yes     # the same for Deepgram's voice, the backup
    uv run hv voice-sheet --results one.json --results two.json [--apply]

Only a person can hear whether a word is said right. Each of two people opens the page, marks
every term on their own and saves a results file. With both files the tool gives how often the
voice was right and how far the two agree; `--apply` writes the respellings they typed for the
terms both found wrong into `pronunciation.yaml`. Speaking again then costs only what changed.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hirevion_core.ai.prices import PriceBook
from hirevion_core.engine.pronunciation import FILE, Term, pronounce, terms

from .settings import AgentSettings
from .speech import why
from .voice_check import Checked, VoiceOnly, say

FOLDER = Path(".ci-local/voice-sheet")
PAGE = Path(__file__).with_name("voice_sheet.html")
PER_SENTENCE = 3
AT_ONCE = 2
PASS_MARK = 0.98
"""Of the terms, those both listeners find right. One wrong term in fifty is about one in a long
interview; more than that and the candidate notices."""

_SENTENCES = (
    "How have you used {terms} in your work?",
    "What would you explain to a new colleague about {terms}?",
    "Your resume mentions {terms}. Where did they matter most?",
    "When would you not choose {terms}?",
)
_PLACES = (
    "Your resume mentions {terms}. Could you tell me about that time?",
    "Do I have this right: {terms}?",
)


@dataclass(frozen=True, slots=True)
class Line:
    """One sentence of the sheet, with the terms to listen for."""

    text: str
    terms: tuple[Term, ...]

    @property
    def spoken(self) -> str:
        return pronounce(self.text)

    def file(self, voice: str) -> str:
        """Named by what is said and by whom, so a term that didn't change isn't paid for again."""
        return hashlib.sha256(f"{voice}\n{self.spoken}".encode()).hexdigest()[:16] + ".wav"


def _join(words: Sequence[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def lines(words: Sequence[Term] | None = None) -> list[Line]:
    """Every term of the list once, a few to a sentence as an interviewer would name them."""
    groups: dict[str, list[Term]] = {}
    for word in terms() if words is None else words:
        groups.setdefault(word.group, []).append(word)
    sheet: list[Line] = []
    for group, members in groups.items():
        patterns = _PLACES if group.startswith("Indian") else _SENTENCES
        for start in range(0, len(members), PER_SENTENCE):
            some = tuple(members[start : start + PER_SENTENCE])
            pattern = patterns[(start // PER_SENTENCE) % len(patterns)]
            sheet.append(Line(pattern.format(terms=_join([one.written for one in some])), some))
    return sheet


def voice_of(settings: AgentSettings) -> str:
    """The voice's name on the sheet, and in the names of its sound files."""
    if settings.voice_vendor == "elevenlabs":
        return f"{settings.hv_elevenlabs_model} {settings.hv_elevenlabs_voice}"
    return settings.hv_tts_voice


Speaks = Callable[[AgentSettings, str, Path], Awaitable[Checked]]


async def speak(
    settings: AgentSettings, sheet: Sequence[Line], folder: Path, speaks: Speaks = say
) -> int:
    """Speaks what isn't there yet; how many characters that took."""
    voice = voice_of(settings)
    folder.mkdir(parents=True, exist_ok=True)
    turns = asyncio.Semaphore(AT_ONCE)
    used = 0

    async def one(line: Line) -> None:
        nonlocal used
        out = folder / line.file(voice)
        if out.exists():
            return
        async with turns:
            part = out.with_suffix(".part")
            checked = await speaks(settings, line.text, part)
            used += checked.characters
            if checked.failed is not None:
                # The backup's voice on the main voice's sheet would be judged as the main one.
                part.unlink(missing_ok=True)
                raise RuntimeError(f"{voice} didn't speak ({checked.failed})")
            part.replace(out)

    async with asyncio.TaskGroup() as group:
        for line in sheet:
            group.create_task(one(line))
    return used


def page(sheet: Sequence[Line], voice: str) -> str:
    data = {
        "voice": voice,
        "lines": [
            {
                "text": line.text,
                "file": line.file(voice),
                "group": line.terms[0].group,
                "terms": [{"written": one.written, "spoken": one.spoken} for one in line.terms],
            }
            for line in sheet
        ],
    }
    # Inside a script element: `<` could end it.
    text = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return PAGE.read_text(encoding="utf-8").replace("/*SHEET*/null", text)


@dataclass(frozen=True, slots=True)
class Verdict:
    marked: int
    """Terms marked by every listener."""
    right: int
    wrong: tuple[str, ...]
    """Both say wrong."""
    disagreed: tuple[str, ...]
    agreement: float | None
    kappa: float | None
    corrections: Mapping[str, str]

    @property
    def passed(self) -> bool:
        return self.marked > 0 and self.right / self.marked >= PASS_MARK


def kappa(one: Sequence[bool], two: Sequence[bool]) -> float | None:
    """Cohen's kappa for right and wrong; None when a listener gave only one of the two marks to
    everything and so did the other, when it says nothing."""
    total = len(one)
    if total == 0:
        return None
    observed = sum(a == b for a, b in zip(one, two, strict=True)) / total
    a, b = sum(one) / total, sum(two) / total
    expected = a * b + (1 - a) * (1 - b)
    return None if expected == 1 else (observed - expected) / (1 - expected)


def judge(results: Sequence[Mapping[str, Any]]) -> Verdict:
    """What one or two listeners found. Two files must be of the same voice and two people."""
    if not 1 <= len(results) <= 2:
        raise ValueError("give the results of one or two listeners")
    if len({str(one["voice"]) for one in results}) > 1:
        raise ValueError("the two results are of different voices")
    names = [str(one["listener"]).strip().casefold() for one in results]
    if len(set(names)) < len(names):
        raise ValueError("both results are from the same listener")
    known = {term.written for term in terms()}
    marks = [
        {word: mark for word, mark in one["marks"].items() if word in known} for one in results
    ]
    both = [word for word in marks[0] if all(word in one for one in marks)]
    said = [[bool(one[word]["right"]) for word in both] for one in marks]
    wrong = tuple(word for i, word in enumerate(both) if not any(one[i] for one in said))
    corrections = {}
    for word in wrong:
        typed = [" ".join(str(one[word].get("better") or "").split()) for one in marks]
        if better := next((text for text in typed if text), ""):
            corrections[word] = better
    two = len(results) == 2
    return Verdict(
        marked=len(both),
        right=sum(all(one[i] for one in said) for i in range(len(both))),
        wrong=wrong,
        disagreed=tuple(w for i, w in enumerate(both) if len({one[i] for one in said}) > 1),
        agreement=(
            sum(a == b for a, b in zip(*said, strict=True)) / len(both) if two and both else None
        ),
        kappa=kappa(said[0], said[1]) if two else None,
        corrections=corrections,
    )


def respell(text: str, corrections: Mapping[str, str]) -> str:
    """The list's own file with new respellings, its comments and order kept."""
    group_of = {term.written: term.group for term in terms()}
    for written, spoken in corrections.items():
        entry = f"    {json.dumps(written, ensure_ascii=False)}: "
        value = json.dumps(spoken, ensure_ascii=False)
        found = re.search(rf"^{re.escape(entry)}.*$", text, re.MULTILINE)
        if found is not None:
            text = text[: found.start()] + entry + value + text[found.end() :]
            continue
        start = re.search(rf"^{re.escape(group_of[written])}:$", text, re.MULTILINE)
        if start is None:
            raise ValueError(f"{written} is no longer in the list")
        following = re.compile(r"^\S", re.MULTILINE).search(text, start.end())
        end = following.start() if following else len(text)
        part = text[start.end() : end]
        # Sent as written until now. In these capitals only: `Go` must not change `go`.
        part = re.sub(rf"(?m)^    - {re.escape(written)}\n", "", part)
        part = re.sub(rf"(?<=[\[ ]){re.escape(written)}(?:, |(?=\]))", "", part)
        if "\n  exact:\n" in part:
            part = part.replace("\n  exact:\n", f"\n  exact:\n{entry}{value}\n", 1)
        else:
            part = part.replace("\n  as_written:", f"\n  exact:\n{entry}{value}\n  as_written:", 1)
        text = text[: start.end()] + part + text[end:]
    return text


def _results(paths: Sequence[Path], *, apply: bool, file: Path = FILE) -> int:
    verdict = judge([json.loads(path.read_text(encoding="utf-8")) for path in paths])
    if not verdict.marked:
        print("Nobody has marked a term yet.")
        return 1
    share = verdict.right / verdict.marked
    print(f"{verdict.right} of {verdict.marked} terms are said right ({share:.1%}).")
    if verdict.agreement is None:
        print("One listener only: a second one, on their own, shows how far to trust this.")
    else:
        sure = "" if verdict.kappa is None else f", kappa {verdict.kappa:.2f}"
        print(f"The two listeners agree on {verdict.agreement:.1%} of the terms{sure}.")
    if verdict.wrong:
        print("Wrong: " + ", ".join(verdict.wrong))
    if verdict.disagreed:
        print("Listen again together: " + ", ".join(verdict.disagreed))
    if apply and verdict.corrections:
        file.write_text(
            respell(file.read_text(encoding="utf-8"), verdict.corrections),
            encoding="utf-8",
            newline="\n",
        )
        print("Changed: " + ", ".join(f"{a} ({b})" for a, b in verdict.corrections.items()))
        print("Run hv voice-sheet --yes again to hear those.")
    print(
        f"The mark to reach is {PASS_MARK:.0%}: " + ("reached." if verdict.passed else "not yet.")
    )
    return 0 if verdict.passed else 1


def main() -> None:
    from .agent import repo_env_file

    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--yes", action="store_true", help="Speak: this is a paid service.")
    parser.add_argument("--backup", action="store_true", help="The backup vendor's voice.")
    parser.add_argument("--group", help="Only the groups whose name holds this.")
    parser.add_argument("--out", type=Path, default=FOLDER)
    parser.add_argument("--results", type=Path, action="append", default=[])
    parser.add_argument("--apply", action="store_true", help="Write the corrections to the list.")
    args = parser.parse_args()
    if args.results:
        try:
            raise SystemExit(_results(args.results, apply=args.apply))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise SystemExit(f"Those results can't be read: {error}.") from None
    settings = VoiceOnly(_env_file=repo_env_file())  # type: ignore[call-arg]
    if args.backup:
        settings = settings.model_copy(update={"hv_tts_provider": "deepgram"})
    chosen = [one for one in terms() if (args.group or "").casefold() in one.group.casefold()]
    if not chosen:
        raise SystemExit(f"No group's name holds {args.group}.")
    sheet, voice = lines(chosen), voice_of(settings)
    new = [line for line in sheet if not (args.out / line.file(voice)).exists()]
    characters = sum(len(line.spoken) for line in new)
    model = voice.split()[0]
    cost = PriceBook.load().cost(model, characters=characters)
    price = "" if cost is None else f", about ${cost:.2f} at list price"
    print(f"{len(chosen)} terms in {len(sheet)} sentences, said by {voice}.")
    print(f"To speak: {len(new)} sentences, {characters} characters{price}.")
    if new and not args.yes:
        print("Nothing was spoken. Add --yes to go on.")
        return
    try:
        used = asyncio.run(speak(settings, sheet, args.out))
    except* Exception as errors:
        raise SystemExit(
            f"Stopped: {why(errors.exceptions[0])}. What was spoken is kept."
        ) from None
    out = args.out / f"{'backup' if args.backup else 'voice'}.html"
    out.write_text(page(sheet, voice), encoding="utf-8")
    print(f"{used} characters were spoken. Open this page to listen: {out.resolve()}")


if __name__ == "__main__":
    main()
