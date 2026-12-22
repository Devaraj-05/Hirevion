"""The run and the report of `hv eval-vision` (`vision_eval` has the set, the pictures and the
scoring)."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import vision_eval as ev
from .vision_eval import Clip, Item, Look, Result, Setting, Span, Split, Watcher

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
    shipped: Setting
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


def settings(*shipped: Setting) -> list[Setting]:
    """Every setting tried, the shipped ones among them."""
    tried = {Setting(score, hold) for score in ev.SCORES for hold in ev.HOLDS}
    return sorted(tried | set(shipped), key=lambda s: (s.hold, s.score))


def sweep(
    clips: Sequence[Clip],
    looks: dict[str, list[Look]],
    episodes: dict[Setting, dict[str, list[Span]]],
    shipped: Setting,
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
    return Swept(then, shipped, results, episodes)


def measure(
    root: Path,
    items: list[Item],
    folder: Path,
    *,
    ffmpeg: str | None = None,
    say: Callable[[str], None] = lambda _: None,
) -> Report:
    """Runs the product's detector over the whole set, then both watchers' rules."""
    from hirevion_vision_agent.detector import LABELS, MODEL_SHA256, MediaPipeDetector
    from hirevion_vision_agent.watch import HOLD_SECONDS, PHONE_MIN_SCORE

    began = time.monotonic()
    there = [item for item in items if (folder / item.filename).exists()]
    missing = [item.id for item in items if item not in there]
    clips = ev.made_clips(there, folder) + ev.recorded_clips(there, folder, ffmpeg)
    answers = ev.Answers(folder / "answers.json", f"{MODEL_SHA256}|{','.join(LABELS)}")
    earlier = {
        watcher: ev.Answers(folder / f"answers-before-{watcher}.json", f"{MODEL_SHA256}|{labels}")
        for watcher, labels in ev.BEFORE_LABELS.items()
    }
    looks: dict[str, list[Look]] = {}
    before: dict[Watcher, dict[str, list[Look]]] = {watcher: {} for watcher in WATCHERS}
    detector = MediaPipeDetector()
    detectors = {name: MediaPipeDetector(labels=ev.BEFORE_LABELS[name]) for name in WATCHERS}
    try:
        for number, clip in enumerate(clips, start=1):
            looks[clip.id] = found = answers.of(clip, detector.detect)
            # The agent's labels differ only by `remote`, so its answers do where one was seen.
            before["third_eye"][clip.id] = (
                earlier["third_eye"].of(clip, detectors["third_eye"].detect)
                if any(seen.remote for seen in found)
                else found
            )
            # The desktop looks once a second: every other look.
            before["desktop"][clip.id] = earlier["desktop"].of(
                clip, detectors["desktop"].detect, every=2
            )
            if number % 25 == 0 or number == len(clips):
                say(f"{number} of {len(clips)} videos looked at")
    finally:
        detector.close()
        for other in detectors.values():
            other.close()
    agent_ships = Setting(PHONE_MIN_SCORE, HOLD_SECONDS["phone"])
    tried = settings(agent_ships)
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
    return Report(there, clips, looks, swept, time.monotonic() - began, missing)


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


def _tag_section(report: Report, watcher: Watcher, setting: Setting) -> list[str]:
    phones, clean = [], []
    for tag, result in by_tag(report, watcher, setting).items():
        name = TAG_NAMES.get(tag, tag)
        if result.phones:
            phones.append([name, f"{result.found} of {result.phones}", percent(result.recall)])
        if minutes := 60 * (result.clean_hours + result.alike_hours):
            clean.append([name, f"{minutes:.0f} min", str(result.false_clean + result.false_alike)])
    return [
        *_table(("With a phone", "Found", "Recall"), phones),
        *_table(("Without a phone", "Watched", "False alarms"), clean),
    ]


def _sweep_section(swept: Swept) -> list[str]:
    rows = []
    for setting, result in swept.results["tune"].items():
        if setting.hold != swept.chosen.hold:
            continue
        marks = [
            word
            for word, named in (("ships now", swept.shipped), ("chosen", swept.chosen))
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
    lines = [
        "# Phone detection, measured",
        "",
        f"- **Run:** {at:%Y-%m-%d %H:%M} UTC, `uv run hv eval-vision`, {report.seconds:.0f} s.",
        f"- **Set:** `{name}`: {sum(photos.values())} photos and {recorded} recordings. "
        f"Tuning half: {photos['tune', 'phone']} photos with a phone, {photos['tune', 'none']} "
        f"without. Checking half: {photos['check', 'phone']} with, {photos['check', 'none']} "
        "without.",
        f"- **Watched:** {len(report.clips)} videos, {seconds / 60:.0f} minutes in all.",
        f"- **Rule for a setting:** at most {ev.MAX_FALSE_ALARMS_PER_HOUR:g} false alarm an hour "
        "on ordinary desks, then the most phones found; of equals the fewest false alarms on "
        "look-alikes, the shorter hold, the higher score. Chosen on the tuning half, reported on "
        "the checking half.",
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
        for word, setting in (("ships now", swept.shipped), ("the rule's choice", swept.chosen)):
            title = f"{WATCHER_NAMES[watcher]}, {word}: {_words(setting)}"
            rows.append(_row(title, swept.results["check"][setting]))
    lines += _table(("Setting", *HEAD), rows)
    for watcher in WATCHERS:
        swept = report.swept[watcher]
        lines += [f"## {WATCHER_NAMES[watcher]}", ""]
        lines += ["Every score on the tuning half:", "", *_sweep_section(swept)]
        lines += [f"Both halves together, by kind of picture ({_words(swept.chosen)}):", ""]
        lines += _tag_section(report, watcher, swept.chosen)
        alarms = false_alarms(report, watcher, swept.chosen)
        lines += [f"False alarms came from: {', '.join(alarms) or 'none'}.", ""]
    if any(item.kind == "photo" for item in report.items):
        lines += ["## What this can't show", "", *(f"- {limit}" for limit in ev.LIMITS), ""]
    return "\n".join(lines).rstrip("\n") + "\n"
