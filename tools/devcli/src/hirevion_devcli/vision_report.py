"""The run and the report of `hv eval-vision` (`vision_eval` has the set, the pictures and the
scoring)."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import vision_eval as ev
from .vision_eval import Clip, Item, Look, Result, Setting, Ships, Span, Split, Watcher

WATCHERS: tuple[Watcher, ...] = ("third_eye", "desktop")
WATCHER_NAMES: dict[Watcher, str] = {
    "third_eye": "The phone's camera (vision agent)",
    "desktop": "The computer's camera (desktop)",
}
TAG_NAMES = {
    "in_hand": "In a hand",
    "on_desk": "On a desk",
    "near": "Near (over 25% of the picture)",
    "middle": "Middle (10 to 25%)",
    "far": "Far (under 10%)",
    "dim": "Dim light",
    "blurred": "Moving",
    "partly_hidden": "Partly hidden",
    "remote": "Remote control",
    "calculator": "Calculator",
    "wallet": "Wallet",
    "tablet": "Tablet",
    "other_object": "Other object or an empty desk",
}


BEFORE: dict[Watcher, Setting] = {"third_eye": Setting(0.4, 2.0), "desktop": Setting(0.5, 2.0)}
"""What shipped before this measurement (ADR-0054, SP-15b), with `vision_eval.BEFORE_LABELS`."""


@dataclass(frozen=True, slots=True)
class Swept:
    """One watcher's results for every setting, on both halves of the set."""

    before: dict[Split, Result]
    """What it did with the settings and labels it had before (`BEFORE`)."""
    ships: Ships
    results: dict[Split, dict[Setting, Result]]
    episodes: dict[Setting, dict[str, list[Span]]]

    @property
    def chosen(self) -> Setting:
        return ev.choose(self.results["tune"])


@dataclass(frozen=True, slots=True)
class Report:
    items: list[Item]
    clips: list[Clip]
    looks: dict[str, list[Look]]
    swept: dict[Watcher, Swept]
    seconds: float
    missing: list[str] = field(default_factory=list)
    looked: int | None = None
    """How many videos this run looked at; the others' answers were kept from an earlier one."""


def settings(*shipped: Setting) -> list[Setting]:
    """Every setting tried, the shipped ones among them."""
    tried = {Setting(score, hold) for score in ev.SCORES for hold in ev.HOLDS}
    return sorted(tried | set(shipped), key=lambda s: (s.hold, s.score))


def sweep(
    clips: Sequence[Clip],
    looks: dict[str, list[Look]],
    episodes: dict[Setting, dict[str, list[Span]]],
    ships: Ships,
    before: tuple[Setting, dict[str, list[Look]], dict[str, list[Span]]],
) -> Swept:
    halves: tuple[Split, ...] = ("tune", "check")
    parts = {half: [clip for clip in clips if clip.item.split == half] for half in halves}
    results = {
        half: {
            setting: ev.score(part, looks, found, setting) for setting, found in episodes.items()
        }
        for half, part in parts.items()
    }
    was, was_looks, was_found = before
    then = {half: ev.score(part, was_looks, was_found, was) for half, part in parts.items()}
    return Swept(then, ships, results, episodes)


@dataclass(frozen=True, slots=True)
class Seen:
    """One video through the detector of today and through each watcher's earlier one."""

    clip: str
    now: list[Look]
    before_agent: list[Look] | None
    """None when it can't differ: the agent's labels differ only by `remote`."""
    before_desktop: list[Look]
    """The desktop looks once a second: every other look."""


class _Eyes:
    """The detectors and the videos of one process."""

    def __init__(self, items: list[Item], folder: Path, ffmpeg: str | None) -> None:
        from hirevion_vision_agent.detector import MediaPipeDetector

        self.clips = {clip.id: clip for clip in _clips(items, folder, ffmpeg)}
        self._now = MediaPipeDetector()
        self._agent = MediaPipeDetector(labels=ev.BEFORE_LABELS["third_eye"])
        self._desktop = MediaPipeDetector(labels=ev.BEFORE_LABELS["desktop"])

    def see(self, name: str) -> Seen:
        clip = self.clips[name]
        now = ev.look_through(clip, self._now.detect)
        remote = any(seen.remote for seen in now)
        return Seen(
            name,
            now,
            ev.look_through(clip, self._agent.detect) if remote else None,
            ev.look_through(clip, self._desktop.detect, every=2),
        )


_eyes: _Eyes | None = None


def _open_eyes(items: list[Item], folder: Path, ffmpeg: str | None) -> None:
    global _eyes
    _eyes = _Eyes(items, folder, ffmpeg)


def _see(name: str) -> Seen:
    if _eyes is None:
        raise RuntimeError("the process hasn't opened its detectors")
    return _eyes.see(name)


def _clips(items: list[Item], folder: Path, ffmpeg: str | None) -> list[Clip]:
    return ev.made_clips(items, folder) + ev.recorded_clips(items, folder, ffmpeg)


def measure(
    root: Path,
    items: list[Item],
    folder: Path,
    *,
    ffmpeg: str | None = None,
    say: Callable[[str], None] = lambda _: None,
    workers: int = 1,
) -> Report:
    """Runs the product's detector over the whole set, then both watchers' rules. The model takes
    most of the time, so `workers` processes share the videos; what one run has looked at, the
    next one doesn't."""
    from hirevion_vision_agent.detector import LABELS, MODEL_SHA256
    from hirevion_vision_agent.watch import (
        HOLD_SECONDS,
        PHONE_MIN_SCORE,
        PHONE_SURE_SCORE,
        PHONE_SURE_SECONDS,
    )

    began = time.monotonic()
    there = [item for item in items if (folder / item.filename).exists()]
    missing = [item.id for item in items if item not in there]
    clips = _clips(there, folder, ffmpeg)
    answers = ev.Answers(folder / "answers.json", f"{MODEL_SHA256}|{','.join(LABELS)}")
    earlier = {
        watcher: ev.Answers(folder / f"answers-before-{watcher}.json", f"{MODEL_SHA256}|{labels}")
        for watcher, labels in ev.BEFORE_LABELS.items()
    }
    looks: dict[str, list[Look]] = {}
    before: dict[Watcher, dict[str, list[Look]]] = {watcher: {} for watcher in WATCHERS}
    named = {clip.id: clip for clip in clips}

    def kept(clip: Clip) -> bool:
        now = answers.kept(clip)
        return (
            now is not None
            and earlier["desktop"].kept(clip, every=2) is not None
            and (
                not any(seen.remote for seen in now) or earlier["third_eye"].kept(clip) is not None
            )
        )

    left = [clip.id for clip in clips if not kept(clip)]
    if left:
        with ProcessPoolExecutor(
            max(1, workers), initializer=_open_eyes, initargs=(there, folder, ffmpeg)
        ) as pool:
            for number, seen in enumerate(pool.map(_see, left), start=1):
                clip = named[seen.clip]
                if seen.before_agent is not None:
                    earlier["third_eye"].keep(clip, seen.before_agent)
                earlier["desktop"].keep(clip, seen.before_desktop, every=2)
                answers.keep(clip, seen.now)
                if number % 25 == 0 or number == len(left):
                    say(f"{number} of {len(left)} videos looked at")
    for clip in clips:
        looks[clip.id] = found = answers.kept(clip) or []
        before["third_eye"][clip.id] = (
            earlier["third_eye"].kept(clip) or found
            if any(seen.remote for seen in found)
            else found
        )
        before["desktop"][clip.id] = earlier["desktop"].kept(clip, every=2) or []
    agent_ships = Ships(
        Setting(PHONE_MIN_SCORE, HOLD_SECONDS["phone"]),
        Setting(PHONE_SURE_SCORE, PHONE_SURE_SECONDS),
    )
    tried = settings(*agent_ships)
    agent = {
        setting: {name: ev.agent_episodes(found, setting) for name, found in looks.items()}
        for setting in tried
    }
    desktop_ships, desktop = ev.desktop_episodes(root, folder, looks, tried)
    was = BEFORE["third_eye"]
    agent_was = {name: ev.agent_episodes(f, was) for name, f in before["third_eye"].items()}
    _, desktop_was = ev.desktop_episodes(root, folder, before["desktop"], [BEFORE["desktop"]])
    swept: dict[Watcher, Swept] = {
        "third_eye": sweep(clips, looks, agent, agent_ships, (was, before["third_eye"], agent_was)),
        "desktop": sweep(
            clips,
            looks,
            desktop,
            desktop_ships,
            (BEFORE["desktop"], before["desktop"], desktop_was[BEFORE["desktop"]]),
        ),
    }
    took = time.monotonic() - began
    return Report(there, clips, looks, swept, took, missing, looked=len(left))


# The report.


def percent(value: float | None) -> str:
    return "-" if value is None else f"{100 * value:.0f}%"


def _rate(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def _table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    return [
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
        *("| " + " | ".join(row) + " |" for row in rows),
        "",
    ]


def _words(setting: Setting) -> str:
    return f"score {setting.score:.2f}, held {setting.hold:g} s"


def _row(name: str, result: Result) -> list[str]:
    return [
        name,
        f"{result.found} of {result.phones} ({percent(result.recall)})",
        percent(result.precision),
        f"{result.false_clean} in {60 * result.clean_hours:.0f} min",
        _rate(result.false_per_hour),
        f"{result.false_alike} in {60 * result.alike_hours:.0f} min",
    ]


HEAD = (
    "Phones found (recall)",
    "Precision",
    "False alarms, ordinary desks",
    "An hour",
    "False alarms, look-alikes",
)


def by_tag(report: Report, watcher: Watcher, setting: Setting) -> dict[str, Result]:
    """The setting's results on both halves together, for each kind of picture."""
    episodes = report.swept[watcher].episodes[setting]
    groups: dict[str, list[Clip]] = {}
    for clip in report.clips:
        for tag in ev.tags_of(clip):
            groups.setdefault(tag, []).append(clip)
    order = [*TAG_NAMES, *sorted(set(groups) - set(TAG_NAMES))]
    return {
        tag: ev.score(groups[tag], report.looks, episodes, setting)
        for tag in order
        if tag in groups
    }


def false_alarms(report: Report, watcher: Watcher, setting: Setting) -> list[str]:
    """The videos without a phone that raised an episode."""
    episodes = report.swept[watcher].episodes[setting]
    return [clip.id for clip in report.clips if not clip.seen and episodes[clip.id]]


def _tag_section(report: Report, watcher: Watcher) -> list[str]:
    ships = report.swept[watcher].ships
    phones, clean = [], []
    sure = by_tag(report, watcher, ships.sure)
    for tag, possible in by_tag(report, watcher, ships.possible).items():
        name, both = TAG_NAMES.get(tag, tag), (possible, sure[tag])
        if possible.phones:
            found = [f"{r.found} of {r.phones} ({percent(r.recall)})" for r in both]
            phones.append([name, *found])
        if minutes := 60 * (possible.clean_hours + possible.alike_hours):
            false = [str(r.false_clean + r.false_alike) for r in both]
            clean.append([name, f"{minutes:.0f} min", *false])
    return [
        *_table(("With a phone", "Kept to look at", "Counted as a phone"), phones),
        *_table(("Without a phone", "Watched", "Kept to look at", "Counted as a phone"), clean),
    ]


def _sweep_section(swept: Swept) -> list[str]:
    rows = []
    for setting, result in swept.results["tune"].items():
        if setting.hold != swept.chosen.hold:
            continue
        marks = [
            word
            for word, named in (("counts as a phone", swept.ships.sure), ("chosen", swept.chosen))
            if named == setting
        ]
        name = f"{setting.score:.2f}" + (f" ({', '.join(marks)})" if marks else "")
        rows.append(_row(name, result))
    return _table((f"Score, held {swept.chosen.hold:g} s", *HEAD), rows)


def render(report: Report, *, name: str, at: datetime | None = None) -> str:
    """The report as Markdown (`docs/evals/2026-12-vision.md`)."""
    at = at or datetime.now(UTC)
    photos = Counter(
        (item.split, "phone" if item.has_phone else "none")
        for item in report.items
        if item.kind == "photo"
    )
    recorded = sum(item.kind == "clip" for item in report.items)
    seconds = sum(len(found) for found in report.looks.values()) * ev.LOOK_SECONDS
    kept = 0 if report.looked is None else len(report.clips) - report.looked
    lines = [
        "# Phone detection, measured",
        "",
        f"- **Run:** {at:%Y-%m-%d %H:%M} UTC, `uv run hv eval-vision`, {report.seconds:.0f} s"
        + (f"; the detector's answers for {kept} videos are from an earlier run." if kept else "."),
        f"- **Set:** `{name}`: {sum(photos.values())} photos and {recorded} recordings. "
        f"Tuning half: {photos['tune', 'phone']} photos with a phone, {photos['tune', 'none']} "
        f"without. Checking half: {photos['check', 'phone']} with, {photos['check', 'none']} "
        "without.",
        f"- **Watched:** {len(report.clips)} videos, {seconds / 60:.0f} minutes in all.",
        f"- **Rule for a setting:** at most {ev.MAX_FALSE_ALARMS_PER_HOUR:g} false alarm an hour "
        "on ordinary desks, then the most phones found; of equals the fewest false alarms on "
        "look-alikes, the shorter hold, the higher score. Chosen on the tuning half, reported on "
        "the checking half.",
        "- **Two steps:** from the rule's setting a sighting counts as a phone, and the candidate "
        "and the recruiter are told. From a lower one it is only kept with its picture, for a "
        "person to look at (ADR-0112).",
        f"- **Found** means: one episode while the phone is in view, most of its sightings on the "
        f"phone itself (boxes overlapping by {ev.MATCH_IOU:g} or more).",
    ]
    if report.missing:
        lines.append(f"- **Left out, not downloaded:** {', '.join(report.missing)}.")
    lines += ["", "## Before and after, on the checking half", ""]
    rows = []
    for watcher in WATCHERS:
        swept = report.swept[watcher]
        name_before = f"{WATCHER_NAMES[watcher]}, before: {_words(BEFORE[watcher])}"
        rows.append(_row(name_before, swept.before["check"]))
        ships = [
            ("kept for a person to look at", swept.ships.possible),
            ("counts as a phone", swept.ships.sure),
        ]
        if swept.chosen != swept.ships.sure:
            ships.append(("the rule's choice, not shipped", swept.chosen))
        for word, setting in ships:
            title = f"{WATCHER_NAMES[watcher]}, {word}: {_words(setting)}"
            rows.append(_row(title, swept.results["check"][setting]))
    lines += _table(("Setting", *HEAD), rows)
    for watcher in WATCHERS:
        swept = report.swept[watcher]
        lines += [f"## {WATCHER_NAMES[watcher]}", ""]
        lines += ["Every score on the tuning half:", "", *_sweep_section(swept)]
        lines += ["Both halves together, by kind of picture:", ""]
        lines += _tag_section(report, watcher)
        alarms = false_alarms(report, watcher, swept.ships.sure)
        lines += [f"What was wrongly counted as a phone: {', '.join(alarms) or 'nothing'}.", ""]
    if any(item.kind == "photo" for item in report.items):
        lines += ["## What this can't show", "", *(f"- {limit}" for limit in ev.LIMITS), ""]
    return "\n".join(lines).rstrip("\n") + "\n"
