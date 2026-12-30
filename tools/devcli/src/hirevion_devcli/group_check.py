"""`hv bias-check` (audit Q150, ADR-0145): do groups of people fare differently? It compares how
often each group was selected, and what scores it got, from one file with a row per person.

Hirevion holds nobody's sex, age or origin, and this doesn't change that. The groups come from
people who agreed to say them for this purpose, in a file somebody prepares and deletes
(docs/legal/eu-ai-act/bias-examination.md). The command reads that file and nothing else: no
database, no network. It stores nothing, and it never prints figures of fewer than five people,
who could be recognised in them.

The file is a CSV with a header. `selected` (yes/no) and `score` (a number) are the results, at
least one of them; `job` is optional and keeps people of different jobs from being compared. Every
other column is a way of grouping. A column that could say who somebody is stops the run."""

from __future__ import annotations

import csv
import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import fmean, median, variance

from hirevion_core.stats import Z95, wilson

FOUR_FIFTHS = 0.8
SHOWN_FROM = 5
"""Smaller groups are named and not counted: their figures would be about recognisable people."""
CONCLUDED_FROM = 30
"""Smaller groups are shown with their figures and called too few to conclude from."""
MOST_GROUPS = 12
"""A column with more different values isn't a grouping: a date of birth, or a name."""
CLEAR_GAP = 0.2
"""Cohen's "small": a fifth of the scores' own spread."""
UNSAID = "(not said)"

RESULTS = frozenset({"selected", "score", "job"})
IDENTIFYING = (
    "name",
    "mail",
    "phone",
    "mobile",
    "candidate",
    "application",
    "interview",
    "address",
    "birth",
    "dob",
    "aadhaar",
    "pan",
    "passport",
    "resume",
    "url",
    "id",
)
YES = frozenset({"yes", "y", "true", "1"})
NO = frozenset({"no", "n", "false", "0"})


class NotReadable(ValueError):
    """The file can't be used; the message says why, without repeating what is in it."""


@dataclass(frozen=True, slots=True)
class Row:
    groups: dict[str, str]
    job: str
    selected: bool | None
    score: float | None


@dataclass(frozen=True, slots=True)
class Selection:
    people: int
    selected: int
    rate: float
    low: float
    high: float
    ratio: float | None
    """Its rate over the highest group's rate."""
    p: float | None
    """Fisher's exact test against that group."""


@dataclass(frozen=True, slots=True)
class Scores:
    people: int
    mean: float
    middle: float
    gap: float
    """Points above (+) or below (-) everybody else for the same jobs."""
    low: float
    high: float
    spreads: float | None
    """The gap in standard deviations."""


@dataclass(frozen=True, slots=True)
class Group:
    name: str
    people: int
    selection: Selection | None = None
    scores: Scores | None = None

    @property
    def hidden(self) -> bool:
        return self.people < SHOWN_FROM

    @property
    def concluded(self) -> bool:
        return self.people >= CONCLUDED_FROM and self.name != UNSAID

    @property
    def under_four_fifths(self) -> bool:
        chosen = self.selection
        return chosen is not None and chosen.ratio is not None and chosen.ratio < FOUR_FIFTHS

    @property
    def clear_gap(self) -> bool:
        """Lower than everybody else, by more than chance and by enough to matter. The group above
        is the same finding seen from the other side, so it isn't named."""
        scores = self.scores
        return (
            scores is not None
            and scores.spreads is not None
            and scores.spreads <= -CLEAR_GAP
            and scores.high < 0
        )


@dataclass(frozen=True, slots=True)
class Comparison:
    by: str
    groups: list[Group] = field(default_factory=list)

    @property
    def look_into(self) -> list[Group]:
        return [g for g in self.groups if g.concluded and (g.under_four_fifths or g.clear_gap)]


def _identifies(column: str) -> bool:
    words = column.replace("-", "_").replace(" ", "_").split("_")
    return any(word in words or (len(word) > 3 and word in column) for word in IDENTIFYING)


def read(path: Path) -> tuple[list[str], list[Row]]:
    """The grouping columns and the rows. Errors name a column or a line, never a value."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = [(name or "").strip().lower() for name in reader.fieldnames or []]
        if len(set(columns)) != len(columns) or "" in columns:
            raise NotReadable("Each column needs a name of its own in the first line")
        for column in columns:
            if column not in RESULTS and _identifies(column):
                raise NotReadable(
                    f"Take out the column {column!r}: the file must not say who anybody is"
                )
        if not {"selected", "score"} & set(columns):
            raise NotReadable("The file needs a column 'selected' (yes or no) or 'score'")
        dimensions = [column for column in columns if column not in RESULTS]
        if not dimensions:
            raise NotReadable("The file needs at least one column to group people by")
        rows = [
            _row(dict(zip(columns, record.values(), strict=False)), dimensions, line)
            for line, record in enumerate(reader, start=2)
        ]
    if not rows:
        raise NotReadable("The file has no rows")
    for dimension in dimensions:
        if len({row.groups[dimension] for row in rows}) > MOST_GROUPS:
            raise NotReadable(
                f"The column {dimension!r} has more than {MOST_GROUPS} different values. Use "
                "bands, such as an age from 40 to 49"
            )
    return dimensions, rows


def _row(record: dict[str, object], dimensions: Sequence[str], line: int) -> Row:
    def text(column: str) -> str:
        value = record.get(column)
        return value.strip() if isinstance(value, str) else ""

    chosen = text("selected").lower()
    if chosen and chosen not in YES | NO:
        raise NotReadable(f"Line {line}: 'selected' must be yes or no")
    score: float | None = None
    if text("score"):
        try:
            score = float(text("score"))
        except ValueError:
            raise NotReadable(f"Line {line}: 'score' must be a number") from None
        if not math.isfinite(score):
            raise NotReadable(f"Line {line}: 'score' must be a number")
    return Row(
        groups={dimension: text(dimension) or UNSAID for dimension in dimensions},
        job=text("job"),
        selected=None if not chosen else chosen in YES,
        score=score,
    )


def together(rows: Sequence[Row], dimensions: Sequence[str]) -> tuple[str, list[Row]]:
    """People grouped by several columns at once (women over 50), which can show what each column
    alone hides. Somebody who left one of them empty is in no combined group."""
    unknown = [name for name in dimensions if rows and name not in rows[0].groups]
    if unknown or len(dimensions) < 2:
        raise NotReadable("Name two or more grouping columns of the file, with commas")
    name = " and ".join(dimensions)
    out = []
    for row in rows:
        values = [row.groups[dimension] for dimension in dimensions]
        value = UNSAID if UNSAID in values else ", ".join(values)
        out.append(Row({name: value}, row.job, row.selected, row.score))
    return name, out


def fisher(a: int, n: int, b: int, m: int) -> float:
    """The two-sided exact test of a of n against b of m: how often chance alone would give a
    split at least this uneven. Right for small counts, where the usual test isn't."""
    total = a + b

    def ways(k: int) -> float:
        return (
            math.lgamma(n + 1)
            - math.lgamma(k + 1)
            - math.lgamma(n - k + 1)
            + math.lgamma(m + 1)
            - math.lgamma(total - k + 1)
            - math.lgamma(m - total + k + 1)
        )

    every = [ways(k) for k in range(max(0, total - m), min(n, total) + 1)]
    top = max(every)
    whole = math.fsum(math.exp(way - top) for way in every)
    seen = ways(a) + 1e-9
    return min(1.0, math.fsum(math.exp(way - top) for way in every if way <= seen) / whole)


def compare(rows: Sequence[Row], by: str) -> Comparison:
    """Every group of one column. The highest selection rate is that of the best group with at
    least `CONCLUDED_FROM` people; when none is that large, of the best one shown."""
    members: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        members[row.groups[by]].append(row)

    rates: dict[str, tuple[int, int]] = {}
    for name, people in members.items():
        decided = [row for row in people if row.selected is not None]
        if len(people) >= SHOWN_FROM and len(decided) >= SHOWN_FROM:
            rates[name] = (sum(bool(row.selected) for row in decided), len(decided))
    said = {name: counts for name, counts in rates.items() if name != UNSAID}
    enough = {name: counts for name, counts in said.items() if counts[1] >= CONCLUDED_FROM} or said
    best = max(enough, key=lambda name: enough[name][0] / enough[name][1], default=None)

    # A score is compared with the others for the same job: a job whose people all score high would
    # otherwise look like a group that does.
    levels: dict[str, float] = {}
    by_job: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if row.score is not None:
            by_job[row.job].append(row.score)
    for job, values in by_job.items():
        levels[job] = fmean(values)

    groups = []
    for name, people in sorted(members.items(), key=lambda item: (item[0] == UNSAID, item[0])):
        selection = None
        if name in rates:
            chosen, decided_count = rates[name]
            rate = chosen / decided_count
            low, high = wilson(chosen, decided_count)
            ratio = p = None
            if best is not None and name != UNSAID and len(said) > 1:
                best_chosen, best_count = said[best]
                if best_chosen:
                    ratio = rate / (best_chosen / best_count)
                    p = None if name == best else fisher(chosen, decided_count, *said[best])
            selection = Selection(decided_count, chosen, rate, low, high, ratio, p)
        groups.append(Group(name, len(people), selection, _scores(people, rows, by, name, levels)))
    return Comparison(by, groups)


def _scores(
    people: Sequence[Row], rows: Sequence[Row], by: str, name: str, levels: dict[str, float]
) -> Scores | None:
    own = [row.score for row in people if row.score is not None]
    if len(people) < SHOWN_FROM or len(own) < SHOWN_FROM:
        return None
    here = [row.score - levels[row.job] for row in people if row.score is not None]
    others = [
        row.score - levels[row.job]
        for row in rows
        if row.score is not None and row.groups[by] not in (name, UNSAID)
    ]
    if len(others) < SHOWN_FROM:
        return Scores(len(own), fmean(own), median(own), 0.0, 0.0, 0.0, None)
    gap = fmean(here) - fmean(others)
    own_spread, other_spread = variance(here), variance(others)
    error = Z95 * math.sqrt(own_spread / len(here) + other_spread / len(others))
    pooled = math.sqrt(
        ((len(here) - 1) * own_spread + (len(others) - 1) * other_spread)
        / (len(here) + len(others) - 2)
    )
    return Scores(
        people=len(own),
        mean=fmean(own),
        middle=median(own),
        gap=gap,
        low=gap - error,
        high=gap + error,
        spreads=gap / pooled if pooled else None,
    )


def _verdict(group: Group) -> str:
    if group.name == UNSAID:
        return "not compared"
    if not group.concluded:
        return "too few to conclude"
    found = []
    if group.under_four_fifths:
        found.append("selected less often: look into it")
    if group.clear_gap:
        found.append("scores lower: look into it")
    return "; ".join(found) or "nothing found"


def _chance(p: float | None) -> str:
    if p is None:
        return "-"
    return "under 0.001" if p < 0.001 else f"{p:.3f}"


def markdown(comparisons: Sequence[Comparison], people: int) -> str:
    """The report: totals of groups, no single person."""
    lines = [
        "# Selection and scores by group",
        "",
        f"- **People in the file:** {people}.",
        "- **Impact ratio:** a group's selection rate over the highest group's. Under 0.80 asks "
        "for a closer look (the four-fifths rule). It is a warning sign and not a legal finding.",
        "- **Chance:** how often luck alone would give a difference this large. A small group can "
        "miss a real difference, so a high value is no proof of fairness.",
        "- **Score gap:** points above or below everybody else for the same jobs, with its 95% "
        "range.",
        f"- **Groups under {SHOWN_FROM} people** aren't shown; under {CONCLUDED_FROM}, nothing is "
        "concluded.",
        "",
    ]
    for comparison in comparisons:
        lines += [f"## By {comparison.by}", ""]
        shown = [group for group in comparison.groups if not group.hidden]
        if any(group.selection for group in shown):
            lines += [
                "| Group | People | Selected | Rate (95% range) | Impact ratio | Chance | Result |",
                "|---|---|---|---|---|---|---|",
            ]
            for group in shown:
                chosen = group.selection
                if chosen is None:
                    continue
                ratio = "-" if chosen.ratio is None else f"{chosen.ratio:.2f}"
                lines.append(
                    f"| {_cell(group.name)} | {chosen.people} | {chosen.selected} "
                    f"| {chosen.rate:.0%} ({chosen.low:.0%} to {chosen.high:.0%}) | {ratio} "
                    f"| {_chance(chosen.p)} | {_verdict(group)} |"
                )
            lines.append("")
        if any(group.scores for group in shown):
            lines += [
                "| Group | People | Mean | Median | Score gap (95% range) | In spreads | Result |",
                "|---|---|---|---|---|---|---|",
            ]
            for group in shown:
                scores = group.scores
                if scores is None:
                    continue
                spreads = "-" if scores.spreads is None else f"{scores.spreads:+.2f}"
                lines.append(
                    f"| {_cell(group.name)} | {scores.people} | {scores.mean:.1f} "
                    f"| {scores.middle:.1f} | {scores.gap:+.1f} ({scores.low:+.1f} to "
                    f"{scores.high:+.1f}) | {spreads} | {_verdict(group)} |"
                )
            lines.append("")
        hidden = Counter(group.hidden for group in comparison.groups)[True]
        if hidden:
            lines += [
                f"Not shown, because fewer than {SHOWN_FROM} people are in it: {hidden} "
                f"group{'s' if hidden > 1 else ''}.",
                "",
            ]
        found = comparison.look_into
        names = ", ".join(_cell(group.name) for group in found)
        lines += [
            f"**Look into: {names}.**"
            if found
            else "**No group with enough people stands out.** That isn't proof of fairness.",
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "/").split())


__all__ = [
    "Comparison",
    "Group",
    "NotReadable",
    "Row",
    "compare",
    "fisher",
    "markdown",
    "read",
    "together",
]
