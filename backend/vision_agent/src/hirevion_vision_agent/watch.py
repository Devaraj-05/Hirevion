"""Turns the third eye's detections into episodes (C7-1; product owner, 2026-11-16; PRD §53).

A frame shows a second person when two or more people of a reasonable size are in it, and a
phone when any phone is. An episode starts once that holds for a while (3 s for a person, 2 s
for a phone), tolerating a missed frame, and ends 5 s after the last sighting. The same kind
opens at most one episode a minute, so one situation isn't flagged over and over. Episodes are
evidence for the recruiter, never proof.

C7-2 (2026-11-26) adds PRD §53's other signals, each with its own hold: a secondary screen (a
second screen besides the candidate's own: any two monitors, TVs or laptops) held 5 s; the
candidate out of view (nobody in a readable picture, counted only once they had been seen) held
10 s; hands out of view (the pose's wrists) held 15 s; unusual movement held 4 s; and the view
changed (the phone moved, turned away or covered) held 5 s. Each hold is at least its warning
tier, so an episode is a warning when it is first recorded and alerts live. The last three come
from `scene.py` and `pose.py`; the episode logic is the same for all.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

Kind = Literal[
    "unexpected_person",
    "phone",
    "secondary_screen",
    "left_view",
    "hands_out_of_view",
    "unusual_movement",
    "view_changed",
]
KINDS: tuple[Kind, ...] = (
    "phone",
    "unexpected_person",
    "secondary_screen",
    "left_view",
    "hands_out_of_view",
    "unusual_movement",
    "view_changed",
)
EVENTS: dict[Kind, str] = {
    "unexpected_person": "UNEXPECTED_PERSON_DETECTED",
    "phone": "PHONE_DETECTED",
    "secondary_screen": "SECONDARY_SCREEN_DETECTED",
    "left_view": "CANDIDATE_LEFT_VIEW",
    "hands_out_of_view": "HANDS_OUT_OF_VIEW",
    "unusual_movement": "UNUSUAL_MOVEMENT",
    "view_changed": "THIRD_EYE_VIEW_CHANGED",
}

PERSON_MIN_SCORE = 0.5
# Smaller than this share of the picture is a poster, a photo or a far reflection, not a person.
PERSON_MIN_AREA = 0.02
PHONE_MIN_SCORE = 0.4
# From these a phone counts as one (`hv eval-vision`'s rule for false alarms, ADR-0112). Below
# them it is a possible phone: kept with its picture for a person to look at, never a warning.
PHONE_SURE_SCORE = 0.6
PHONE_SURE_SECONDS = 4.0
SCREEN_MIN_SCORE = 0.5
# A screen smaller than this share of the picture is too far away to read.
SCREEN_MIN_AREA = 0.01
# Two laptop boxes overlapping this much are one laptop found twice.
SAME_BOX_IOU = 0.3
SCREENS = ("tv", "laptop")
HOLD_SECONDS: dict[Kind, float] = {
    "unexpected_person": 3.0,
    "phone": 2.0,
    "secondary_screen": 5.0,
    "left_view": 10.0,
    "hands_out_of_view": 15.0,
    "unusual_movement": 4.0,
    "view_changed": 5.0,
}
# A missed frame (the detector flickers) doesn't break a run; a longer gap does. A longer hold
# allows a proportionally longer gap (C7-2's evaluation: hands, held 15 s, lost a fifth of their
# episodes to two missed looks in a row), with the share below as the guard.
GAP_SECONDS = 1.0
LONG_GAP_SHARE = 0.15


def gap_seconds(kind: Kind) -> float:
    return max(GAP_SECONDS, LONG_GAP_SHARE * HOLD_SECONDS[kind])


# And the run must show the thing in most looks: two short false sightings a frame apart aren't a
# held one (C7-2's evaluation: they were most of the phone's false positives).
HOLD_SHARE = 0.7
CLEAR_AFTER_SECONDS = 5.0
# The candidate not in the picture once for this long, from the first one anything can be made out
# in: the phone doesn't show their place, whatever was said when it was set up.
NEVER_SEEN_SECONDS = 60.0
COOLDOWN_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class Detection:
    label: str
    score: float
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True, slots=True)
class Started:
    kind: Kind
    at: float
    """When the thing was first seen in this run (seconds)."""
    sure: bool = False
    """A phone seen clearly enough and long enough to be one."""
    never_seen: bool = False
    """Out of view, and not seen once since the watch began."""


@dataclass(frozen=True, slots=True)
class Surer:
    """The open episode's possible phone is one."""

    kind: Kind


@dataclass(frozen=True, slots=True)
class Ended:
    kind: Kind
    at: float
    """When it was last seen."""
    started_at: float


def people_and_phones(
    detections: Iterable[Detection],
    width: int,
    height: int,
    *,
    phone_min_score: float = PHONE_MIN_SCORE,
) -> tuple[list[Detection], list[Detection]]:
    """The people (sure enough, and big enough to be in the room) and the phones a frame shows."""
    least = PERSON_MIN_AREA * width * height
    people: list[Detection] = []
    phones: list[Detection] = []
    for found in detections:
        if found.label == "person" and found.score >= PERSON_MIN_SCORE:
            if found.width * found.height >= least:
                people.append(found)
        elif found.label == "cell phone" and found.score >= phone_min_score:
            phones.append(found)
    return people, phones


def _iou(a: Detection, b: Detection) -> float:
    left, top = max(a.x, b.x), max(a.y, b.y)
    right, bottom = min(a.x + a.width, b.x + b.width), min(a.y + a.height, b.y + b.height)
    inter = max(0.0, right - left) * max(0.0, bottom - top)
    union = a.width * a.height + b.width * b.height - inter
    return inter / union if union > 0 else 0.0


def screens(detections: Iterable[Detection], width: int, height: int) -> list[Detection]:
    """The monitors, TVs and laptops big and sure enough to count, a laptop found twice once."""
    least = SCREEN_MIN_AREA * width * height
    kept: list[Detection] = []
    for found in sorted(detections, key=lambda d: -d.score):
        if found.label not in SCREENS or found.score < SCREEN_MIN_SCORE:
            continue
        if found.width * found.height < least:
            continue
        if any(_iou(found, other) >= SAME_BOX_IOU for other in kept):
            continue
        kept.append(found)
    return kept


def surely_a_phone(detections: Iterable[Detection]) -> bool:
    """Whether one frame shows a phone the detector is sure enough of."""
    return any(d.label == "cell phone" and d.score >= PHONE_SURE_SCORE for d in detections)


def seen(detections: Iterable[Detection], width: int, height: int) -> dict[Kind, bool]:
    """What one frame shows: a second person, a phone, a secondary screen, nobody at all. One
    screen in view is the candidate's own (a laptop, or the monitor of a desktop PC, which COCO
    calls `tv`); a second one is the signal (review, 2026-11-26)."""
    found = list(detections)
    people, phones = people_and_phones(found, width, height)
    return {
        "unexpected_person": len(people) >= 2,
        "phone": bool(phones),
        "secondary_screen": len(screens(found, width, height)) >= 2,
        "left_view": not people,
    }


@dataclass(slots=True)
class _Track:
    since: float | None = None
    last_seen: float | None = None
    looks: int = 0
    sightings: int = 0
    open_since: float | None = None
    last_started: float | None = None

    def step(self, now: float, active: bool, *, hold: float, gap: float) -> float | None:
        """One look. Returns since when the thing has been there once that is long enough to
        report, and None otherwise."""
        if self.since is not None:
            self.looks += 1
        if not active:
            if self.open_since is None and (self.last_seen is None or now - self.last_seen >= gap):
                self.since = None
            return None
        if self.since is None:
            self.since, self.looks, self.sightings = now, 1, 0
        self.sightings += 1
        self.last_seen = now
        cooled = self.last_started is None or now - self.last_started >= COOLDOWN_SECONDS
        if not cooled and self.open_since is None:
            # Still the minute after the last episode: a new one, if any, starts after it.
            self.since, self.looks, self.sightings = now, 1, 1
        held = now - self.since >= hold and self.sightings >= HOLD_SHARE * self.looks
        if self.open_since is not None or not held or not cooled:
            return None
        self.open_since, self.last_started = self.since, now
        return self.since

    def gone(self, now: float) -> bool:
        """Whether the open episode's thing has been out of sight long enough."""
        return (
            self.open_since is not None
            and self.last_seen is not None
            and now - self.last_seen >= CLEAR_AFTER_SECONDS
        )

    def finish(self, kind: Kind) -> list[Ended]:
        """Closes the open episode, if any, where the thing was last seen."""
        began, last = self.open_since, self.last_seen
        self.open_since = None
        self.since = None
        return [] if began is None or last is None else [Ended(kind, last, began)]


class Watch:
    """Feeds frames in time order; returns what started or ended at each. `holds` is how long each
    kind must last to be reported; only the measurements give their own (`hv eval-vision`)."""

    def __init__(self, holds: Mapping[Kind, float] = HOLD_SECONDS) -> None:
        self._holds = holds
        self._tracks: dict[Kind, _Track] = {kind: _Track() for kind in KINDS}
        # The same phone, by the stricter score and time.
        self._sure = _Track()
        # Out of view means something once the candidate has been in it, or should have been.
        self._candidate_seen = False
        self._looked_since: float | None = None

    def last_seen(self, kind: Kind) -> float | None:
        """When the kind was last seen (its open episode's latest sighting)."""
        return self._tracks[kind].last_seen

    def update(
        self, now: float, flags: Mapping[Kind, bool], *, sure_phone: bool | None = None
    ) -> list[Started | Surer | Ended]:
        """A kind missing from `flags` is unknown in this frame (a covered picture says nothing
        about where the candidate is): its track stays as it was (review, 2026-11-26).
        `sure_phone`: the frame's phone reaches the stricter score; None when nobody looked."""
        happened: list[Started | Surer | Ended] = []
        if "left_view" in flags:
            if self._looked_since is None:
                self._looked_since = now
            self._candidate_seen = self._candidate_seen or not flags["left_view"]
        missed = self._looked_since is not None and now - self._looked_since >= NEVER_SEEN_SECONDS
        for kind in KINDS:
            if kind not in flags:
                continue
            track = self._tracks[kind]
            active = flags[kind] and (kind != "left_view" or self._candidate_seen or missed)
            since = track.step(now, active, hold=self._holds[kind], gap=gap_seconds(kind))
            if since is not None:
                never = kind == "left_view" and not self._candidate_seen
                happened.append(Started(kind, since, never_seen=never))
            elif not active and track.gone(now):
                happened += track.finish(kind)
        if sure_phone is not None:
            happened += self._surer(now, sure_phone)
        return happened

    def _surer(self, now: float, active: bool) -> list[Started | Surer]:
        since = self._sure.step(now, active, hold=PHONE_SURE_SECONDS, gap=gap_seconds("phone"))
        if since is None:
            if not active and self._sure.gone(now):
                self._sure.finish("phone")
            return []
        phone = self._tracks["phone"]
        if phone.open_since is not None:
            return [Surer("phone")]
        # A clear phone in the minute after a possible one: it doesn't wait for that minute.
        phone.since = phone.open_since = since
        phone.last_seen = phone.last_started = now
        return [Started("phone", since, sure=True)]

    def close_all(self) -> list[Ended]:
        """The open episodes, ended where they were last seen (the watch is stopping)."""
        ended: list[Ended] = []
        for kind in KINDS:
            ended += self._tracks[kind].finish(kind)
        self._sure.finish("phone")
        return ended
