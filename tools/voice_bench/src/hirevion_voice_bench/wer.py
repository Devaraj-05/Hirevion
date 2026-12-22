"""How many words a recogniser got wrong, and how many of the technical ones (ADR-0114).

Two texts are compared after the same clean-up, so only what was heard counts, not how it was
written down: capitals, punctuation, `twenty five` and 25, `organise` and `organize`, `don't` and
`do not`, "um", and the ways to write a term (`Node.js`, `node js`, `NodeJS`). A term becomes one
word, so that a wrong `Kubernetes` is one error, not three.

What is not forgiven: `view` for `Vue`, `Jason` for `JSON`. The answer is read and scored as text.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import cache

from hirevion_core.engine.pronunciation import Term, terms

FILLERS = frozenset(["um", "uh", "umm", "uhm", "hmm", "mm", "mhm", "er", "erm", "ah"])
_SYMBOLS = {
    "c++": "c plus plus",
    "c#": "c sharp",
    "f#": "f sharp",
    ".net": " dot net",
    "b+ ": "b plus ",
    "&": " and ",
    "%": " percent",
    "+": " plus ",
}
_CONTRACTIONS = {
    "can't": "can not",
    "cannot": "can not",
    "won't": "will not",
    "shan't": "shall not",
    "let's": "let us",
    "gonna": "going to",
    "wanna": "want to",
    "okay": "ok",
    "alright": "all right",
}
_ENDINGS = (("n't", " not"), ("'re", " are"), ("'ve", " have"), ("'ll", " will"), ("'m", " am"))
_IS = re.compile(r"\b(it|that|what|there|here|he|she|who|where|how)'s\b")
_BRITISH = {
    "analyse": "analyze",
    "analysed": "analyzed",
    "analysing": "analyzing",
    "behaviour": "behavior",
    "cancelled": "canceled",
    "catalogue": "catalog",
    "centre": "center",
    "centralised": "centralized",
    "colour": "color",
    "defence": "defense",
    "favourite": "favorite",
    "labelled": "labeled",
    "licence": "license",
    "modelling": "modeling",
    "programme": "program",
    "queueing": "queuing",
    "travelling": "traveling",
}
_ISE = re.compile(
    r"\b(\w*(?:author|character|container|custom|final|general|initial|local|maxim|memo|minim|"
    r"modern|normal|optim|organ|parallel|parameter|personal|priorit|random|real|recogn|"
    r"serial|standard|summar|synchron|token|util|visual))is(e|ed|es|er|ing|ation|ations)\b"
)

_UNITS = {
    word: number
    for number, word in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
        ]
    )
}
_TENS = {
    word: 10 * (index + 2)
    for index, word in enumerate(
        [
            "twenty",
            "thirty",
            "forty",
            "fifty",
            "sixty",
            "seventy",
            "eighty",
            "ninety",
        ]
    )
}
_SCALES = {"thousand": 1_000, "lakh": 100_000, "lakhs": 100_000, "million": 1_000_000}
_SCALES |= {"crore": 10_000_000, "crores": 10_000_000, "billion": 1_000_000_000}
_ORDINALS = {"1st": "first", "2nd": "second", "3rd": "third", "4th": "fourth", "5th": "fifth"}


def _numbers(words: Sequence[str]) -> list[str]:
    """Number words as digits: `one hundred and twenty` is 120, `three point one two` 3.12."""
    out: list[str] = []
    at = 0
    while at < len(words):
        total, group, seen, last = 0, 0, False, ""
        while at < len(words):
            word = words[at]
            if word in _UNITS and last in ("", "ten", "hundred", "scale"):
                if last == "ten" and not 0 < _UNITS[word] < 10:
                    break
                group += _UNITS[word]
                last = "unit"
            elif word in _TENS and last in ("", "hundred", "scale"):
                group += _TENS[word]
                last = "ten"
            elif word == "hundred" and last == "unit" and group < 10:
                group *= 100
                last = "hundred"
            elif word in _SCALES and seen and last != "scale":
                total += group * _SCALES[word]
                group, last = 0, "scale"
            elif (
                word == "and"
                and last in ("hundred", "scale")
                and at + 1 < len(words)
                and (words[at + 1] in _UNITS or words[at + 1] in _TENS)
            ):
                pass
            else:
                break
            seen = True
            at += 1
        if not seen:
            out.append(words[at])
            at += 1
            continue
        number = str(total + group)
        decimals = ""
        if at < len(words) and words[at] == "point":
            next_ = at + 1
            while next_ < len(words) and _UNITS.get(words[next_], 10) < 10:
                decimals += str(_UNITS[words[next_]])
                next_ += 1
            at = next_ if decimals else at
        out.append(f"{number}.{decimals}" if decimals else number)
    return out


def words_of(text: str) -> list[str]:
    """The text as plain lower-case words, its terms not yet joined."""
    text = f" {text.casefold()} ".replace("\u2019", "'").replace("\u2018", "'")
    for symbol, said in _SYMBOLS.items():
        text = text.replace(symbol, said)
    for short, long in _CONTRACTIONS.items():
        text = re.sub(rf"\b{short}\b", long, text)
    text = _IS.sub(r"\1 is", text)
    for short, long in _ENDINGS:
        text = re.sub(rf"{short}\b", long, text)
    text = text.replace("'s ", "s ").replace("'", " ")
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = re.sub(r"(?<=\d)\.(?=\d)", "<point>", text)
    text = re.sub(r"[^a-z0-9<>]+", " ", text.replace("<point>", "<>"))
    text = _ISE.sub(r"\1iz\2", text).replace("<>", ".")
    plain = [
        _BRITISH.get(word, _ORDINALS.get(word, word))
        for word in text.split()
        if word not in FILLERS
    ]
    return _letters(_numbers(plain))


def _letters(words: Sequence[str]) -> list[str]:
    """Letters said one by one are one word: `s q l` is sql."""
    out: list[str] = []
    run: list[str] = []
    for word in [*words, ""]:
        if len(word) == 1 and word.isalpha():
            run.append(word)
            continue
        if len(run) > 1 and set(run) - {"a", "i"}:
            out.append("".join(run))
        else:
            out.extend(run)
        run = []
        if word:
            out.append(word)
    return out


VARIANTS: dict[str, tuple[str, ...]] = {
    ".NET": ("dotnet",),
    "C#": ("csharp",),
    "C++": ("cpp",),
    "Kubernetes": ("k8s", "k 8 s"),
    "PostgreSQL": ("postgres ql", "postgres sql"),
    "Spring Boot": ("springboot",),
    "webhook": ("web hook",),
    "WebSocket": ("web socket",),
    "microservices": ("micro services",),
}
_PARTS = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=\d)")


def _forms(written: str) -> set[tuple[str, ...]]:
    ways = {written, re.sub(r"[ ./-]", "", written), _PARTS.sub(" ", written)}
    ways.update(VARIANTS.get(written, ()))
    return {tuple(words) for way in ways if (words := words_of(way))}


@dataclass(frozen=True, slots=True)
class Vocabulary:
    """The terms to look for, each with the ways it is written."""

    forms: dict[tuple[str, ...], str]
    longest: int

    def join(self, words: Sequence[str]) -> list[str]:
        """The words, with each term as one word: its own written form."""
        out: list[str] = []
        at = 0
        while at < len(words):
            for count in range(min(self.longest, len(words) - at), 0, -1):
                term = self.forms.get(tuple(words[at : at + count]))
                if term is not None:
                    out.append(term)
                    at += count
                    break
            else:
                out.append(words[at])
                at += 1
        return out

    @property
    def names(self) -> frozenset[str]:
        return frozenset(self.forms.values())


_ORDINARY = re.compile(
    "ai|airflow|angular|azure|bash|bert|c|cassandra|celery|cypress|dart|electron|elixir|envoy|"
    "excel|flask|flutter|go|heap|helm|hibernate|julia|lambda|oracle|pandas|perl|playwright|"
    "postman|queue|r|rag|react|ruby|rust|scrum|slack|snowflake|spark|swift|thread|vim"
)


def _technical(term: Term) -> bool:
    # `Go`, `REST` or `Spark` in a transcript may be the ordinary word: only an interview about
    # them says that they are terms.
    respelled = term.spoken != term.written
    if term.group.startswith("Indian") or (term.exact and respelled):
        return False
    return _ORDINARY.fullmatch(term.written.casefold()) is None


@cache
def vocabulary(named: frozenset[str] = frozenset()) -> Vocabulary:
    """The product's list of terms, and those `named` for this answer or its job."""
    forms: dict[tuple[str, ...], str] = {}
    listed = [term.written for term in terms() if _technical(term)]
    for written in [*VARIANTS, *listed, *sorted(named)]:
        for form in _forms(written):
            forms.setdefault(form, written)
    return Vocabulary(forms, max(len(form) for form in forms))


@dataclass(frozen=True, slots=True)
class Pair:
    """A word that was said and what was written for it; "" is a word missed or invented."""

    said: str
    heard: str

    @property
    def right(self) -> bool:
        return self.said == self.heard


def align(said: Sequence[str], heard: Sequence[str]) -> list[Pair]:
    """The fewest changes from one to the other, a wrong word before a missed and an added one."""
    rows, columns = len(said) + 1, len(heard) + 1
    cost = [[0] * columns for _ in range(rows)]
    for i in range(rows):
        cost[i][0] = i
    for j in range(columns):
        cost[0][j] = j
    for i in range(1, rows):
        for j in range(1, columns):
            cost[i][j] = min(
                cost[i - 1][j - 1] + (said[i - 1] != heard[j - 1]),
                cost[i - 1][j] + 1,
                cost[i][j - 1] + 1,
            )
    pairs: list[Pair] = []
    i, j = len(said), len(heard)
    while i or j:
        if i and j and cost[i][j] == cost[i - 1][j - 1] + (said[i - 1] != heard[j - 1]):
            i, j = i - 1, j - 1
            pairs.append(Pair(said[i], heard[j]))
        elif i and cost[i][j] == cost[i - 1][j] + 1:
            i -= 1
            pairs.append(Pair(said[i], ""))
        else:
            j -= 1
            pairs.append(Pair("", heard[j]))
    return pairs[::-1]


@dataclass(slots=True)
class Count:
    """What went wrong, in one answer or in many together."""

    words: int = 0
    wrong: int = 0
    missed: int = 0
    invented: int = 0
    terms: int = 0
    terms_wrong: int = 0
    terms_missed: int = 0
    terms_invented: int = 0
    confusions: list[Pair] = field(default_factory=list)

    @property
    def wer(self) -> float | None:
        """Wrong, missed and invented words over the words said; over 1 when much is invented."""
        return (self.wrong + self.missed + self.invented) / self.words if self.words else None

    @property
    def term_errors(self) -> float | None:
        """Terms wrong or missed over the terms said. Those invented are counted apart."""
        return (self.terms_wrong + self.terms_missed) / self.terms if self.terms else None

    @classmethod
    def total(cls, counts: Iterable[Count]) -> Count:
        whole = cls()
        for one in counts:
            for name in cls.__slots__:
                setattr(whole, name, getattr(whole, name) + getattr(one, name))
        return whole


def compare(said: str, heard: str, named: Iterable[str] = ()) -> Count:
    """One answer: what was said against what the recogniser wrote. `named`: the terms of the
    answer or its job that aren't on the product's list, or are ordinary words elsewhere."""
    known = vocabulary(frozenset(named))
    count = Count()
    for pair in align(known.join(words_of(said)), known.join(words_of(heard))):
        term, term_heard = pair.said in known.names, pair.heard in known.names
        count.words += bool(pair.said)
        count.terms += term
        if pair.right:
            continue
        count.confusions.append(pair)
        if not pair.heard:
            count.missed += 1
            count.terms_missed += term
        elif not pair.said:
            count.invented += 1
        else:
            count.wrong += 1
            count.terms_wrong += term
        count.terms_invented += term_heard
    return count


def interval(
    groups: Sequence[Sequence[Count]],
    rate: Callable[[Count], float | None],
    *,
    rounds: int = 2000,
    seed: int = 20261223,
) -> tuple[float, float] | None:
    """The range the rate lies in with 95% confidence, by drawing speakers (each group is one)
    again and again: one person's answers go wrong together, so answers can't be drawn alone.
    None with fewer than two speakers."""
    if len(groups) < 2:
        return None
    each = [Count.total(group) for group in groups]
    chance = random.Random(seed)  # noqa: S311 - a repeatable estimate, not a secret
    found = sorted(
        value
        for _ in range(rounds)
        if (value := rate(Count.total(chance.choices(each, k=len(each))))) is not None
    )
    if not found:
        return None
    return found[int(0.025 * (len(found) - 1))], found[round(0.975 * (len(found) - 1))]
