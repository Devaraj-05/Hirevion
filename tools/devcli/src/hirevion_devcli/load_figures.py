"""What `hv load-interviews` makes of its notes (audit Q154): each level's figures, the checks
they have to pass, and the report. Nothing here starts anything, so it is tested without Docker."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from .load import percentile

MB = 2**20
WITH_SOUND = "with sound"
CONVERSATION_ONLY = "conversation only"
REPLY_P95_SECONDS = 2.5
"""Master plan section 6.8: the first sound within 2.5 s of the last word, for 95 of 100."""
TEXT_P95_SECONDS = 5.0 + 1.55
"""Without sound the reply is the next question's text: the transcript's budget (1.55 s) and the
thinking's (`engine.pace`: 5 s)."""
GREETED_SECONDS = 15.0
"""How long a candidate may wait for the interviewer after joining, with a place free."""
IDLE_SECONDS = 5.0
OWN_DELAY_SECONDS = 0.3
"""When the simulated candidates themselves run later than this, or the PC is this busy, the
figures are the PC's and not the product's."""
BUSY_SHARE = 0.9
HOLE_SHARE = 0.02
"""How many of the questions may have a hole in their sound."""


AWAY = "the interviewer is coming, and the time hasn't started"
"""What the app says while the state has `interviewer_away` (ADR-0166)."""


def limit_of(sound: bool) -> float:
    return REPLY_P95_SECONDS if sound else TEXT_P95_SECONDS


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True, slots=True)
class Times:
    count: int
    p50: float
    p95: float
    worst: float


def times(values: Iterable[float]) -> Times | None:
    ordered = sorted(values)
    if not ordered:
        return None
    return Times(len(ordered), percentile(ordered, 50), percentile(ordered, 95), ordered[-1])


# Missed and doubled turns


@dataclass(frozen=True, slots=True)
class Turns:
    spoken: int
    whole: int
    cut: int
    """Some of their words are missing from the transcript."""
    missed: int
    """Fewer than half of their words are there."""
    doubled: int
    """Turns the transcript has again."""


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def compare(spoken: Sequence[str], written: str) -> Turns:
    """What the candidate said, turn by turn, against the transcript of all of it."""
    said: list[str] = []
    turn_of: list[int] = []
    for turn, text in enumerate(spoken):
        words = _words(text)
        said += words
        turn_of += [turn] * len(words)
    heard = _words(written)
    kept: Counter[int] = Counter()
    extra = 0
    usual = max(1, len(said) // max(1, len(spoken)))
    for what, a1, a2, b1, b2 in SequenceMatcher(None, said, heard, autojunk=False).get_opcodes():
        if what == "equal":
            kept.update(turn_of[a1:a2])
        elif what in ("insert", "replace"):
            extra += round(max(0, (b2 - b1) - (a2 - a1)) / usual)
    sizes = Counter(turn_of)
    shares = [kept[turn] / sizes[turn] for turn in sizes]
    return Turns(
        spoken=len(spoken),
        whole=sum(share >= 0.999 for share in shares),
        cut=sum(0.5 <= share < 0.999 for share in shares),
        missed=sum(share < 0.5 for share in shares),
        doubled=extra,
    )


# What the processes and the containers used


@dataclass(frozen=True, slots=True)
class Use:
    """What some processes used together: processor cores, on average and at most, and memory."""

    cores: float = 0.0
    cores_most: float = 0.0
    memory_mb: float = 0.0


def used(notes: Iterable[Mapping[str, Any]], role: str, since: float, until: float) -> Use:
    """All of `role`'s processes in a stretch of time. A moment's cores are over about 5 s."""
    by_process: dict[int, list[tuple[float, float, float]]] = defaultdict(list)
    for one in notes:
        if one["what"] == "used" and one["role"] == role and since <= one["at"] <= until:
            by_process[one["pid"]].append((one["at"], one["cpu"], one["memory"]))
    cores = memory = 0.0
    moments: Counter[int] = Counter()
    for looks in by_process.values():
        looks.sort()
        first, last = looks[0], looks[-1]
        if last[0] > first[0]:
            cores += (last[1] - first[1]) / (last[0] - first[0])
        memory += max(look[2] for look in looks)
        for number in range(0, len(looks) - 5, 5):
            a, b = looks[number], looks[number + 5]
            moments[int(a[0] // 5)] += (b[1] - a[1]) / (b[0] - a[0])  # type: ignore[assignment]
    most = max((float(value) for value in moments.values()), default=0.0)
    return Use(cores, max(cores, most), memory / MB)


_UNITS = {"B": 1 / MB, "KIB": 1 / 1024, "MIB": 1.0, "GIB": 1024.0, "KB": 1e3 / MB, "MB": 1e6 / MB}


def container_use(line: str) -> tuple[str, float, float] | None:
    """One line of `docker stats --format '{{json .}}'`: the name, the cores and the MB."""
    try:
        told = json.loads(line)
        cores = float(told["CPUPerc"].rstrip("%")) / 100
        found = re.match(r"([\d.]+)\s*([A-Za-z]+)", told["MemUsage"])
        if found is None:
            return None
        return told["Name"], cores, float(found[1]) * _UNITS[found[2].upper()]
    except (ValueError, KeyError, TypeError):
        return None


def container_total(looks: Iterable[tuple[float, float]]) -> Use:
    found = list(looks)
    if not found:
        return Use()
    cores = [one[0] for one in found]
    return Use(sum(cores) / len(cores), max(cores), max(one[1] for one in found))


def log_warnings(text: str) -> Counter[str]:
    """An agent's warnings and errors, each with how often it came. Ids are left out, so the same
    warning in ten interviews is one line."""
    found: Counter[str] = Counter()
    for line in text.splitlines():
        try:
            told = json.loads(line)
        except ValueError:
            continue
        if isinstance(told, dict) and told.get("level") in ("WARNING", "ERROR", "CRITICAL"):
            message = re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "…", str(told.get("message")))
            found[
                re.sub(r"\d+(\.\d+)?", "#", message.splitlines()[0] if message else "")[:160]
            ] += 1
    return found


# A level


@dataclass
class Next:
    """The interview after the last one that was planned."""

    place_free: bool
    """Whether a worker had a free place for it."""
    greeted_after: float | None = None
    waited: float = 0.0
    told: list[str] = field(default_factory=list)
    """What the app could show the candidate while they waited."""
    worker: str | None = None
    how: str = "didn't end"


@dataclass
class Level:
    interviews: int
    sound: bool
    workers: int
    places: int
    """Interviews one worker takes."""
    ended: Counter[str] = field(default_factory=Counter)
    errors: Counter[str] = field(default_factory=Counter)
    completed: int = 0
    """By the database."""
    replies: dict[str, list[float]] = field(default_factory=dict)
    """Each interview's reply times in seconds."""
    questions: list[float] = field(default_factory=list)
    """From the last word to the next question's first sound."""
    no_reply: int = 0
    asked_again: int = 0
    """How often somebody had to say again that they want to stop."""
    not_told: int = 0
    """How often the screen didn't say whose turn it was."""
    asked: int = 0
    holed: int = 0
    """Questions with a hole in their sound."""
    longest_hole: float = 0.0
    turns: Turns = field(default_factory=lambda: Turns(0, 0, 0, 0, 0))
    greeted: list[float] = field(default_factory=list)
    started: list[float] = field(default_factory=list)
    by_worker: dict[str, int] = field(default_factory=dict)
    """The most interviews each worker held at the same time."""
    interviewers_most: int = 0
    dropped: int = 0
    back: list[float] = field(default_factory=list)
    plateau: float = 0.0
    """Seconds in which all of the interviews were running."""
    idle: Use = field(default_factory=Use)
    """The agents before the first interview."""
    agents: Use = field(default_factory=Use)
    api: Use = field(default_factory=Use)
    worker: Use = field(default_factory=Use)
    """The background worker: it scores what is finished meanwhile."""
    candidates: Use = field(default_factory=Use)
    containers: dict[str, Use] = field(default_factory=dict)
    connections: int = 0
    connections_most: int = 0
    """What the database allows."""
    commits: float = 0.0
    """A second."""
    vendors: dict[str, int] = field(default_factory=dict)
    """The most connections open at once, by what they are for."""
    own_delay: float = 0.0
    """How late the simulated candidates' own processes ran: 95% of the looks, each the worst of
    five seconds, were within this. One hiccup of a busy PC spoils one answer, not the level."""
    busy: float = 0.0
    busy_most: float = 0.0
    memory_free_mb: float = 0.0
    """The least there was."""
    warnings: Counter[str] = field(default_factory=Counter)
    next: Next | None = None
    stopped: str | None = None
    """Why the level was cut short; its figures are then of an unfinished run."""

    @property
    def name(self) -> str:
        return f"{self.interviews} {WITH_SOUND if self.sound else CONVERSATION_ONLY}"

    @property
    def reply(self) -> Times | None:
        return times(second for one in self.replies.values() for second in one)

    @property
    def memory_each(self) -> float:
        return max(0.0, self.agents.memory_mb - self.idle.memory_mb) / max(1, self.interviews)

    @property
    def cores_each(self) -> float:
        return self.agents.cores / max(1, self.interviews)


def plateau(notes: Iterable[Mapping[str, Any]], planned: set[str]) -> tuple[float, float] | None:
    """From the last interview's greeting to the first one's end: while all of them ran. None when
    they never did."""
    greeted: dict[str, float] = {}
    over: list[float] = []
    for one in notes:
        if one.get("interview") in planned:
            if one["what"] == "greeted":
                greeted[one["interview"]] = one["at"]
            elif one["what"] == "over":
                over.append(one["at"])
    if len(greeted) < len(planned) or not over or min(over) <= max(greeted.values()):
        return None
    return max(greeted.values()), min(over)


def level_figures(level: Level, notes: Sequence[Mapping[str, Any]], extra: str | None) -> None:
    """Fills in what the processes noted; `extra` is the interview after the last planned one."""
    running: Counter[str] = Counter()
    most: Counter[str] = Counter()
    lateness: list[float] = []
    for one in sorted(notes, key=lambda note: note["at"]):
        what, interview = one["what"], one.get("interview")
        if what == "job":
            running[one["worker"]] += 1
            most[one["worker"]] = max(most[one["worker"]], running[one["worker"]])
        elif what == "job_over":
            running[one["worker"]] -= 1
        elif what == "late":
            lateness.append(one["seconds"])
        elif what == "vendor":
            level.vendors[one["service"]] = one["most"]
        if what == "interviewers":
            level.interviewers_most = max(level.interviewers_most, one["count"])
        if interview is None or interview == extra:
            continue
        if what == "started":
            level.started.append(one["seconds"])
        elif what == "greeted":
            level.greeted.append(one["seconds"])
        elif what == "answer":
            level.replies.setdefault(interview, []).append(one["seconds"])
            if one.get("question") is not None:
                level.questions.append(one["question"])
                level.asked += 1
                level.holed += one["holes"] > 0
                level.longest_hole = max(level.longest_hole, one["longest_hole"])
        elif what == "no_reply":
            level.no_reply += 1
        elif what == "asked_again":
            level.asked_again += 1
        elif what == "not_told":
            level.not_told += 1
        elif what == "dropped":
            level.dropped += 1
        elif what == "back":
            level.back.append(one["seconds"])
        elif what == "over":
            level.ended[one["how"]] += 1
            if one.get("error"):
                level.errors[one["error"]] += 1
    level.by_worker = dict(most)
    level.own_delay = late.p95 if (late := times(lateness)) is not None else 0.0
    first = min((one["at"] for one in notes if one["what"] == "job"), default=None)
    if first is not None:
        level.idle = used(notes, "agent", first - IDLE_SECONDS, first)
    planned = {one["interview"] for one in notes if one.get("interview") not in (None, extra)}
    if len(planned) == level.interviews and (window := plateau(notes, planned)) is not None:
        level.plateau = window[1] - window[0]
        level.agents = used(notes, "agent", *window)
        level.api = used(notes, "api", *window)
        level.worker = used(notes, "worker", *window)
        level.candidates = used(notes, "candidates", *window)
    if extra is not None and level.next is not None:
        next_figures(level.next, [one for one in notes if one.get("interview") == extra])


def next_figures(found: Next, notes: Sequence[Mapping[str, Any]]) -> None:
    for one in notes:
        if one["what"] == "greeted":
            found.greeted_after = found.waited = one["seconds"]
        elif one["what"] == "waiting":
            found.waited = max(found.waited, one["seconds"])
            notice = one.get("notice")
            told = one.get("message") or (json.dumps(notice, sort_keys=True) if notice else "")
            if one.get("interviewer_away"):
                told = AWAY
            if told and told not in found.told:
                found.told.append(told)
        elif one["what"] == "job":
            found.worker = one["worker"]
        elif one["what"] == "over":
            found.how = one["how"]


def turns_of(
    notes: Iterable[Mapping[str, Any]], transcripts: Mapping[str, str], extra: str | None
) -> Turns:
    """All interviews' turns together."""
    spoken: dict[str, list[str]] = defaultdict(list)
    for one in sorted((n for n in notes if n["what"] == "said"), key=lambda note: note["at"]):
        if one["interview"] != extra:
            spoken[one["interview"]].append(one["text"])
    found = [compare(texts, transcripts.get(one, "")) for one, texts in spoken.items()]
    return Turns(*(sum(getattr(one, name) for one in found) for name in Turns.__dataclass_fields__))


# The checks


def checks(level: Level) -> list[Check]:
    found: list[Check] = []

    def note(name: str, ok: bool, detail: str) -> None:
        found.append(Check(name, ok, detail))

    count = level.interviews
    note(
        "Every interview was finished",
        level.ended["goodbye"] == level.completed == count,
        f"{level.ended['goodbye']} of {count} heard the goodbye, {level.completed} are completed"
        + "".join(f"; {number} {how}" for how, number in level.ended.items() if how != "goodbye")
        + (f"; {level.asked_again} had to say it again" if level.asked_again else ""),
    )
    reply, limit = level.reply, limit_of(level.sound)
    note(
        "The interviewer answers in time",
        reply is not None and reply.p95 <= limit and level.no_reply == 0,
        "no reply was measured"
        if reply is None
        else f"half within {reply.p50:.2f} s, 95% within {reply.p95:.2f} s (limit {limit:.2f}), "
        f"the worst {reply.worst:.2f} s; {level.no_reply} without a reply",
    )
    turns = level.turns
    note(
        "No turn is lost or doubled",
        turns.spoken > 0 and turns.missed == turns.doubled == turns.cut == 0,
        f"{turns.spoken} spoken: {turns.whole} whole, {turns.cut} with words missing, "
        f"{turns.missed} missed, {turns.doubled} doubled",
    )
    note(
        "Who lost the connection came back",
        len(level.back) == level.dropped,
        f"{len(level.back)} of {level.dropped}"
        + (f", heard again after {max(level.back):.1f} s at most" if level.back else ""),
    )
    note(
        "No worker held more than its places",
        bool(level.by_worker) and max(level.by_worker.values()) <= level.places,
        ", ".join(f"{name}: {held}" for name, held in sorted(level.by_worker.items()))
        + f" (places: {level.places})",
    )
    note(
        "The database had connections to spare",
        0 < level.connections < 0.8 * level.connections_most,
        f"{level.connections} of {level.connections_most} at most",
    )
    if level.sound:
        note(
            "The interviewer was there quickly",
            len(level.greeted) == count and max(level.greeted) <= GREETED_SECONDS,
            f"{len(level.greeted)} of {count}, the last after "
            f"{max(level.greeted, default=0):.1f} s (limit {GREETED_SECONDS:.0f})",
        )
        note(
            "The screen said whose turn it was",
            level.not_told == 0,
            f"{level.not_told} times it didn't",
        )
        note(
            "The voice has no holes",
            level.asked > 0 and level.holed <= HOLE_SHARE * level.asked,
            f"{level.holed} of {level.asked} questions, the longest {level.longest_hole:.2f} s",
        )
        note(
            "One interviewer in a room",
            level.interviewers_most == 1,
            f"{level.interviewers_most} at most",
        )
    if level.next is not None:
        found.append(next_check(level.next))
    note(
        "This PC kept up with the test itself",
        level.own_delay <= OWN_DELAY_SECONDS and level.busy <= BUSY_SHARE,
        f"the candidates ran {level.own_delay * 1000:.0f} ms late (limit "
        f"{OWN_DELAY_SECONDS * 1000:.0f}), the processors were {level.busy:.0%} busy (limit "
        f"{BUSY_SHARE:.0%}); past a limit, the times above are the PC's and not the product's",
    )
    return found


def next_check(found: Next) -> Check:
    name = "The next interview is looked after"
    if found.place_free:
        ok = found.greeted_after is not None and found.greeted_after <= GREETED_SECONDS
        return Check(
            name,
            ok,
            f"a place was free: greeted after {found.greeted_after:.1f} s"
            if found.greeted_after is not None
            else f"a place was free, but no interviewer came in {found.waited:.0f} s",
        )
    told = f"was told: {'; '.join(found.told)}" if found.told else "was told NOTHING"
    came = (
        f"an interviewer came after {found.greeted_after:.0f} s"
        if found.greeted_after is not None
        else f"no interviewer had come after {found.waited:.0f} s"
    )
    return Check(
        name,
        found.greeted_after is not None and bool(found.told),
        f"every place was taken: the candidate {told}; {came}",
    )


# The report


@dataclass
class Outcome:
    machine: str
    minutes: float
    sound: bool = True
    levels: list[Level] = field(default_factory=list)
    not_run: list[int] = field(default_factory=list)
    stopped: str | None = None

    @property
    def ok(self) -> bool:
        return (
            bool(self.levels)
            and not self.stopped
            and all(check.ok for level in self.levels for check in checks(level))
        )


def as_json(outcome: Outcome) -> dict[str, Any]:
    levels = []
    for level in outcome.levels:
        # `asdict` can't copy a Counter.
        counted = {name: dict(getattr(level, name)) for name in ("ended", "errors", "warnings")}
        plain = replace(level, ended=Counter(), errors=Counter(), warnings=Counter())
        told = asdict(plain) | counted
        told["reply"] = asdict(level.reply) if level.reply else None
        told["by_interview"] = [
            asdict(found) for one in level.replies.values() if (found := times(one)) is not None
        ]
        told["memory_each_mb"], told["cores_each"] = level.memory_each, level.cores_each
        told["checks"] = [asdict(check) for check in checks(level)]
        del told["replies"]
        levels.append(told)
    return {
        "machine": outcome.machine,
        "minutes": outcome.minutes,
        "kind": WITH_SOUND if outcome.sound else CONVERSATION_ONLY,
        "stopped": outcome.stopped,
        "not_run": outcome.not_run,
        "levels": levels,
    }


def _row(name: str, cells: Iterable[str]) -> str:
    return f"| {name} | " + " | ".join(cells) + " |"


def _reply_cell(level: Level, name: str) -> str:
    return f"{getattr(level.reply, name):.2f} s" if level.reply else "none"


def _started(level: Level) -> str:
    found = times(level.started)
    return f"{found.p95:.2f} s" if found else "none"


def _spread(level: Level) -> str:
    """The slowest interview's own 95%: an average over all of them can hide one bad interview."""
    found = [spread.p95 for one in level.replies.values() if (spread := times(one)) is not None]
    return f"{max(found):.2f} s" if found else "none"


def _use(use: Use) -> str:
    if use == Use():
        return "not measured"
    return f"{use.cores:.2f} cores ({use.cores_most:.2f} at most), {use.memory_mb:.0f} MB"


def _idle(level: Level) -> str:
    return f"{level.idle.memory_mb:.0f} MB" if level.idle != Use() else "not measured"


def _each(level: Level, name: str, form: str, unit: str) -> str:
    return "not measured" if level.agents == Use() else f"{getattr(level, name):{form}} {unit}"


def markdown(outcome: Outcome) -> str:
    now = datetime.now(UTC)
    kind = WITH_SOUND if outcome.sound else CONVERSATION_ONLY
    lines = [
        f"# Interviews at once, {kind}",
        "",
        f"`uv run hv load-interviews`, {now:%Y-%m-%d}, {outcome.machine}. "
        f"**{'Passed' if outcome.ok else 'NOT passed'}.**",
        "",
    ]
    if outcome.stopped:
        lines += [f"**Stopped by itself:** {outcome.stopped}.", ""]
    if outcome.not_run:
        lines += [f"Not run: {', '.join(map(str, outcome.not_run))} interviews.", ""]
    if outcome.levels:
        lines += _section(outcome.levels, outcome.sound, outcome.minutes)
    return "\n".join(lines).rstrip() + "\n"


def _section(levels: Sequence[Level], sound: bool, minutes: float) -> list[str]:
    about = (
        "Real LiveKit, the real interview agent with its real speech plugins, a stand-in for the "
        "speech vendors that reads the words out of the sound it gets, and the mock AI with a "
        "vendor's delays. The reply time is from the candidate's last sound to the "
        "interviewer's first."
        if sound
        else "The interviewer's own conversation, database and Valkey work and the mock AI with a "
        "vendor's delays, **with no LiveKit, voice or recogniser**. The reply time is from the "
        "last word to the next question's text. Don't compare these numbers with those with "
        "sound, and don't size the agents by them."
    )
    rows = [
        ("Finished", [f"{level.ended['goodbye']} of {level.interviews}" for level in levels]),
        ("Reply: half within", [_reply_cell(level, "p50") for level in levels]),
        ("Reply: 95% within", [_reply_cell(level, "p95") for level in levels]),
        ("Reply: the worst", [_reply_cell(level, "worst") for level in levels]),
        ("The slowest interview: 95% within", [_spread(level) for level in levels]),
        (
            "Turns: whole / cut / missed / doubled",
            [
                f"{t.whole} / {t.cut} / {t.missed} / {t.doubled}"
                for t in (level.turns for level in levels)
            ],
        ),
        ("Workers, and places in each", [f"{level.workers}, {level.places}" for level in levels]),
        ("Agents, all together", [_use(level.agents) for level in levels]),
        (
            "Agents, before the first interview",
            [_idle(level) for level in levels],
        ),
        (
            "**Each interview's processor**",
            [_each(level, "cores_each", ".3f", "cores") for level in levels],
        ),
        (
            "**Each interview's memory**",
            [_each(level, "memory_each", ".0f", "MB") for level in levels],
        ),
        ("From the sign-in to the start: 95% within", [_started(level) for level in levels]),
        ("The API", [_use(level.api) for level in levels]),
        *(
            [("The background worker", [_use(level.worker) for level in levels])]
            if any(level.worker.memory_mb for level in levels)
            else []
        ),
        *(
            (name, [_use(level.containers.get(key, Use())) for level in levels])
            for name, key in (
                *((("LiveKit", "livekit"),) if sound else ()),
                ("PostgreSQL", "postgres"),
                ("Valkey", "valkey"),
            )
        ),
        (
            "Database connections, and what it allows",
            [f"{level.connections} of {level.connections_most}" for level in levels],
        ),
        ("Database commits a second", [f"{level.commits:.0f}" for level in levels]),
        (
            "The whole PC",
            [f"{level.busy:.0%} busy ({level.busy_most:.0%} at most)" for level in levels],
        ),
        ("Free memory at its least", [f"{level.memory_free_mb:.0f} MB" for level in levels]),
        ("All at once for", [f"{level.plateau:.0f} s" for level in levels]),
    ]
    if sound:
        rows += [
            (
                "Vendor connections at once",
                [", ".join(f"{n} {what}" for what, n in level.vendors.items()) for level in levels],
            ),
            ("The candidates' own delay", [f"{level.own_delay * 1000:.0f} ms" for level in levels]),
        ]
    lines = [
        about,
        "",
        _row("", [f"{level.interviews} at once" for level in levels]),
        "|---" * (len(levels) + 1) + "|",
        *(_row(name, cells) for name, cells in rows),
        "",
        f"Each candidate answered questions for {minutes:g} minutes.",
        "",
    ]
    for level in levels:
        lines += [f"## {level.interviews} at once: checks", "", "| Check | | |", "|---|---|---|"]
        lines += [
            f"| {check.name} | {'yes' if check.ok else '**NO**'} | {check.detail} |"
            for check in checks(level)
        ]
        lines.append("")
        if level.stopped:
            lines += [f"Cut short: {level.stopped}.", ""]
        if level.errors:
            lines += [f"- Error, {n} times: `{text}`" for text, n in level.errors.items()] + [""]
        if level.warnings:
            lines += [
                f"- The agents warned {n} times: {text}"
                for text, n in level.warnings.most_common(8)
            ]
            lines.append("")
    return lines


def write(outcome: Outcome, report: Path | None, json_file: Path | None) -> None:
    for path, text in (
        (report, markdown(outcome)),
        (json_file, json.dumps(as_json(outcome), indent=2) + "\n"),
    ):
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
