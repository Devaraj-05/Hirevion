"""What text-to-speech is given for technical text (§42, ADR-0114); captions keep the written form.

The words are in `pronunciation.yaml`. Plain respelling, because it is the one thing both of the
interviewer's voices take. Beside the list there are rules for what no list can hold: complexity
(`O(n log n)`), versions (`Python 3.12`), names from code (`useEffect`, `max_connections`,
`package.json`), and names typed in capitals, which a voice would spell out.

`Pronouncer` takes text as it arrives. A term cut in two by a chunk's end is held back until the
rest of it comes; whole text, which is what the engine says, passes straight through.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

FILE = Path(__file__).with_name("pronunciation.yaml")


@dataclass(frozen=True, slots=True)
class Term:
    written: str
    spoken: str
    group: str
    exact: bool = False
    """Matched only in these capitals: `REST`, never `rest`."""


@cache
def terms(path: Path = FILE) -> tuple[Term, ...]:
    """Every term of the list, those sent as written included."""
    found: list[Term] = []
    groups: dict[str, dict[str, Any]] = yaml.safe_load(path.read_text(encoding="utf-8"))
    for group, kinds in groups.items():
        for written, spoken in (kinds.get("say") or {}).items():
            found.append(Term(str(written), str(spoken), group))
        for written, spoken in (kinds.get("exact") or {}).items():
            found.append(Term(str(written), str(spoken), group, exact=True))
        for written in kinds.get("as_written") or ():
            found.append(Term(str(written), str(written), group, exact=True))
    return tuple(found)


_EXACT = {term.written: term.spoken for term in terms() if term.exact}
_ANY = {term.written.casefold(): term.spoken for term in terms() if not term.exact}


def _alternatives(words: Iterable[str]) -> str:
    # The longest first: `PL/SQL` before `SQL`.
    return "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))


# A term stands alone: not inside a word, and not the end of a dotted or symbol name. A plural
# `s` is allowed after letters (`JVMs`).
_TERM = re.compile(
    rf"(?<![\w.#+@])(?:(?P<exact>{_alternatives(_EXACT)})|(?P<any>(?i:{_alternatives(_ANY)})))"
    r"(?P<plural>s)?(?![\w#+])"
)
_LETTERS = re.compile(r"(?:^| )[A-Z]$")

_COMPLEXITY = re.compile(r"(?<!\w)(?P<bound>[OΘΩ])\((?P<inside>[^()]{1,24}(?:\([^()]{1,8}\))?)\)")
_BOUNDS = {"O": "O", "Θ": "theta", "Ω": "omega"}
_POWERS = {"2": "squared", "3": "cubed", "²": "squared", "³": "cubed"}

_VERSION = re.compile(r"(?<![\w.])(?P<v>v)?(?P<numbers>\d+(?:\.\d+)+)(?![\w.]*\w)")
_OPENER = re.compile(
    "A|About|After|All|An|And|At|Between|But|By|For|From|If|In|Is|It|Of|On|Only|Or|Over|So|Than|"
    "The|To|Under|With"
)
"""Words with a capital that name no product: "By 1.5 times" is no version."""
_FILE = re.compile(
    r"(?<![\w./])(?P<name>[A-Za-z_][\w-]*)?\.(?P<ending>json|ya?ml|toml|py|js|ts|tsx|jsx|java|sql|"
    r"csv|xml|html|css|env|txt|md|sh|log|exe|dll|lock|gitignore|dockerignore)(?!\w)"
)
_ENDINGS = {
    "yml": "yamel",
    "py": "P Y",
    "js": "J S",
    "ts": "T S",
    "tsx": "T S X",
    "jsx": "J S X",
    "txt": "text",
    "md": "M D",
    "sh": "S H",
    "exe": "E X E",
    "dll": "D L L",
    "env": "env",
    "gitignore": "git ignore",
    "dockerignore": "docker ignore",
}
_SNAKE = re.compile(r"(?<![\w./])(?:__\w+?__|_*[A-Za-z][A-Za-z0-9]*(?:_+[A-Za-z0-9]+)+_*)(?!\w)")
_CAMEL = re.compile(r"(?<![\w./])[a-z][a-z0-9]+(?:[A-Z][a-z0-9]+)+(?!\w)")
_CALL = re.compile(r"(?<=\w)\(\)")
_SHOUTED = re.compile(r"(?<![\w.&/-])[A-Z]{5,}(?![\w&/-])")
_VOWEL = re.compile(r"[AEIOUY]")
_OPERATORS = {
    "===": "triple equals",
    "!==": "not triple equals",
    "==": "double equals",
    "!=": "not equals",
    ">=": "greater than or equal to",
    "<=": "less than or equal to",
    "&&": "and",
    "||": "or",
    "=>": "arrow",
    "->": "arrow",
}
_OPERATOR = re.compile(rf"(?<!\S)(?:{_alternatives(_OPERATORS)})(?!\S)")


def _say_term(match: re.Match[str]) -> str:
    exact = match["exact"]
    spoken = _EXACT[exact] if exact is not None else _ANY[match["any"].casefold()]
    if match["plural"] is None:
        return spoken
    # "J V M's": without the apostrophe a voice reads "M s" as two letters.
    return f"{spoken}'s" if _LETTERS.search(spoken) else f"{spoken}s"


def _say_complexity(match: re.Match[str]) -> str:
    inside = match["inside"]
    inside = re.sub(r"\^?([²³])|\^([23])\b", lambda m: f" {_POWERS[m[1] or m[2]]}", inside)
    inside = re.sub(r"\^\(?(\w+)\)?", r" to the \1", inside)
    inside = re.sub(r"[*·]", " times ", inside).replace("+", " plus ")
    inside = re.sub(r"(?<![A-Za-z])[a-z](?![A-Za-z])", lambda m: m[0].upper(), inside)
    return " ".join(f"{_BOUNDS[match['bound']]} of {inside}".split())


def _say_identifier(name: str) -> str:
    words = name.strip("_").replace("_", " ")
    if name.startswith("__") and name.endswith("__"):
        words = f"dunder {words}"
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", words).lower()


def _say_file(match: re.Match[str]) -> str:
    name, ending = match["name"], match["ending"]
    spoken = _ENDINGS.get(ending) or _ANY.get(ending, ending)
    return f"{name} dot {spoken}" if name else f"dot {spoken}"


def _say_versions(text: str, before: str) -> str:
    def said(match: re.Match[str]) -> str:
        numbers = match["numbers"].split(".")
        previous = (before + text[: match.start()]).split()
        # A plain number keeps its point: "waits 1.25 seconds" is no version.
        named = bool(previous) and previous[-1][0].isupper() and not _OPENER.fullmatch(previous[-1])
        if match["v"] is None and len(numbers) < 3 and not named:
            return match[0]
        spoken = " point ".join(numbers)
        return f"version {spoken}" if match["v"] else spoken

    return _VERSION.sub(said, text)


def pronounce(text: str, *, before: str = "", names: Iterable[str] = ()) -> str:
    """`text` as text-to-speech should be given it. `before`: what was said just before it;
    `names`: people's names, never read as letters when they were typed in capitals."""
    shouted = {part for name in names for part in name.split() if part.isupper() and len(part) > 1}
    text = text.replace("`", "")
    text = _COMPLEXITY.sub(_say_complexity, text)
    text = _say_versions(text, before)
    text = _CALL.sub("", text)
    if shouted:
        people = re.compile(rf"(?<!\w)(?:{_alternatives(shouted)})(?!\w)")
        text = people.sub(lambda match: match[0].title(), text)
    # Before the file names, so that `Node.js` is a term and `package.json` a file.
    text = _TERM.sub(_say_term, text)
    text = _FILE.sub(_say_file, text)
    text = _SNAKE.sub(lambda match: _say_identifier(match[0]), text)
    text = _CAMEL.sub(lambda match: _say_identifier(match[0]), text)
    text = _OPERATOR.sub(lambda match: _OPERATORS[match[0]], text)
    return _SHOUTED.sub(
        lambda match: match[0].title() if _VOWEL.search(match[0]) else match[0], text
    )


def _openings() -> frozenset[str]:
    """The beginnings of the terms with a space in them: `B+ ` of `B+ tree`."""
    found: set[str] = set()
    for term in terms():
        words = term.written.casefold().split()
        found.update(" ".join(words[:count]) for count in range(1, len(words)))
    return frozenset(found)


_OPENINGS = _openings()
_LONGEST_OPENING = max((len(one.split()) for one in _OPENINGS), default=0)
# `O(n log` is one term until its bracket closes.
_OPEN_BOUND = re.compile(r"(?<!\w)[OΘΩ]\([^)]{0,24}$")


class Pronouncer:
    """`pronounce` for text that arrives in pieces, whose ends fall anywhere."""

    def __init__(self, names: Iterable[str] = ()) -> None:
        self._names = tuple(names)
        self._held = ""
        self._before = ""

    def feed(self, piece: str) -> str:
        """What can be said now. The last word is held back: more of it may come."""
        self._held += piece
        return self._say(self._ready())

    def finish(self) -> str:
        return self._say(len(self._held))

    def _ready(self) -> int:
        held = self._held
        end = len(held)
        while end and not held[end - 1].isspace():
            end -= 1
        bound = _OPEN_BOUND.search(held[:end])
        if bound is not None:
            end = bound.start()
        for count in range(_LONGEST_OPENING, 0, -1):
            tail = re.search(rf"(?:\S+\s+){{{count}}}$", held[:end])
            if tail is not None and " ".join(tail[0].casefold().split()) in _OPENINGS:
                return tail.start()
        return end

    def _say(self, end: int) -> str:
        ready, self._held = self._held[:end], self._held[end:]
        if not ready:
            return ""
        spoken = pronounce(ready, before=self._before, names=self._names)
        self._before = f"{self._before}{ready}"[-80:]
        return spoken
