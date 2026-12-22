"""`hv eval-vision`: how well the product finds a phone in the camera's picture, measured (C9).

The labelled set is a manifest (`docs/evals/vision-set.json`, or one made with
`docs/evals/recording-guide.md`): photos with boxes round their phones, and videos with the
seconds in which a phone is in view. Each entry says where it came from, under which licence, and
who agreed to it. Media never go into git: `--fetch` downloads the photos to a git-ignored folder
and checks each one.

What runs is the product: the detector the vision agent runs on the phone's camera (the desktop
bundles the same model), the agent's `watch.Watch`, and the desktop's phone check and rules,
through `scripts/phone-report.test.mjs`. Only the detector's score floor and the rules' settings
vary, and the detector's answers are kept, so trying every setting costs one run of the model.

From each photo come a few pictures (as it is, dim, partly hidden, blurred, far away) and short
videos in which the picture drifts, breathes and flickers as a camera's does. That is no
substitute for people in real rooms: `LIMITS` says what it can't show.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import subprocess
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from .desktop_measure import measure_desktop

if TYPE_CHECKING:
    from hirevion_vision_agent.watch import Detection

Pixels = NDArray[np.uint8]
Box = tuple[float, float, float, float]
"""Left, top, width and height, as shares of the picture."""
Span = tuple[float, float]
"""From and to, in seconds."""
Split = Literal["tune", "check"]
Watcher = Literal["third_eye", "desktop"]

PLACES = ("in_hand", "on_desk")
LOOKALIKES = ("remote", "calculator", "wallet", "tablet")
TAGS = frozenset({*PLACES, *LOOKALIKES, "other_object", "partly_hidden", "dim", "backdrop"})
"""What a manifest may say of a picture. `backdrop`: a desk with room for a phone further away.
How far a phone is comes from the size of its box (`distance`)."""

LIMITS = (
    "The photos are other people's stock photos, not candidates in their rooms; most show the "
    "phone larger and better lit than an interview's cameras do.",
    "The dim, hidden, blurred and far pictures are made from them by a program: real darkness, "
    "hands and distance look different.",
    "A video made from one photo has one scene, so its looks aren't independent: a photo is "
    "found all the time or never.",
    "False alarms per hour are measured with a look-alike or a desk in view all the time, which "
    "is harder than an ordinary hour, and on too little footage to tell 0.5 an hour from 1.",
)

WIDTH = 960
"""The detector scales its input to 448 pixels; a camera's 1280 make no difference to it."""
LOOK_SECONDS = 0.5
"""The vision agent looks twice a second, the desktop once."""
PHONE_LOOKS = 12
CLEAN_LOOKS = 40
MATCH_IOU = 0.3
SLACK_SECONDS = 1.0
FAR_WIDTHS = (0.15, 0.08)

SCORES = tuple(round(0.3 + 0.05 * step, 2) for step in range(11))
HOLDS = (2.0, 3.0, 4.0)
MAX_FALSE_ALARMS_PER_HOUR = 1.0
"""The rule for choosing a setting (ADR-0112): of the settings with at most this many false alarms
an hour on ordinary desks and rooms, the one that finds the most phones; of equals, the fewest
false alarms on look-alikes, then the shorter hold, then the higher score. Look-alikes have no
limit of their own because no setting could keep it: the detector is as sure of a calculator as
of a phone. They are measured and reported, and are why a phone is a sign for a person to check."""

BEFORE_LABELS: dict[Watcher, tuple[str, ...]] = {
    "third_eye": ("person", "cell phone", "laptop", "tv"),
    "desktop": ("cell phone",),
}
"""What the detector could call an object before this measurement: a remote only a phone."""


class ManifestError(ValueError):
    """The labelled set breaks its own rules; the message says which entry and how."""


@dataclass(frozen=True, slots=True)
class Item:
    """One labelled photo or video."""

    id: str
    kind: Literal["photo", "clip"]
    split: Split
    tags: frozenset[str]
    source: str
    licence: str
    consent: str
    author: str = ""
    licence_url: str = ""
    url: str = ""
    pixels_sha256: str = ""
    """Of the picture, not of its file: the same photo comes with new metadata at times."""
    file: str = ""
    phones: tuple[Box, ...] = ()
    """A photo's phones."""
    seen: tuple[Span, ...] = ()
    """When a video has a phone in view."""

    @property
    def has_phone(self) -> bool:
        return bool(self.phones or self.seen)

    @property
    def filename(self) -> str:
        return self.file or f"{self.id}.jpg"


def _box(value: Any) -> Box:
    left, top, width, height = (float(part) for part in value)
    inside = left >= 0 and top >= 0 and left + width <= 1.001 and top + height <= 1.001
    if not (inside and width > 0 and height > 0):
        raise ValueError("a box must lie inside the picture, as shares of it")
    return left, top, width, height


def _span(value: Any) -> Span:
    start, end = (float(part) for part in value)
    if not 0 <= start < end:
        raise ValueError("a span must be [from, to] in seconds")
    return start, end


def _item(raw: dict[str, Any]) -> Item:
    kind, split = raw.get("kind"), raw.get("split")
    if kind not in ("photo", "clip") or split not in ("tune", "check"):
        raise ValueError("kind is photo or clip, split is tune or check")
    for field in ("source", "licence", "consent"):
        if not str(raw.get(field, "")).strip():
            raise ValueError(f"{field} is missing: nothing is used without it")
    tags = frozenset(raw.get("tags", []))
    if unknown := tags - TAGS:
        raise ValueError(f"unknown tags: {', '.join(sorted(unknown))}")
    url, digest, file = (str(raw.get(field, "")) for field in ("url", "pixels_sha256", "file"))
    if url and not (url.startswith("https://") and len(digest) == 64):
        raise ValueError("a download needs an https address and its pixels_sha256")
    if not url and not file:
        raise ValueError("url or file must say where the media is")
    if file and (Path(file).is_absolute() or ".." in Path(file).parts):
        raise ValueError("file is a path inside the media folder")
    phones = tuple(_box(box) for box in raw.get("phones", []))
    seen = tuple(_span(span) for span in raw.get("seen", []))
    if (seen and kind == "photo") or (phones and kind == "clip"):
        raise ValueError("a photo has phones (boxes), a clip has seen (seconds)")
    if (phones or seen) and tags & {*LOOKALIKES, "other_object"}:
        raise ValueError("an entry with a phone can't count as one of the look-alikes")
    return Item(
        id=str(raw["id"]),
        kind=kind,
        split=split,
        tags=tags,
        source=str(raw["source"]),
        licence=str(raw["licence"]),
        consent=str(raw["consent"]),
        author=str(raw.get("author", "")),
        licence_url=str(raw.get("licence_url", "")),
        url=url,
        pixels_sha256=digest,
        file=file,
        phones=phones,
        seen=seen,
    )


def parse_manifest(text: str) -> list[Item]:
    """The labelled set's entries; `ManifestError` names the first one that breaks a rule."""
    try:
        raw = json.loads(text)["items"]
    except (ValueError, KeyError, TypeError) as error:
        raise ManifestError(f"not a labelled set: {error}") from None
    items: list[Item] = []
    for number, entry in enumerate(raw, start=1):
        name = entry.get("id") if isinstance(entry, dict) else None
        try:
            item = _item(entry)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise ManifestError(f"entry {name or number}: {error}") from None
        if any(item.id == other.id for other in items):
            raise ManifestError(f"entry {item.id}: the id is used twice")
        items.append(item)
    if not items:
        raise ManifestError("the set is empty")
    return items


# Fetching.


def fetch(
    items: Sequence[Item],
    folder: Path,
    download: Callable[[str], bytes],
    *,
    pause: Callable[[], None] = lambda: time.sleep(1.0),
) -> list[str]:
    """Downloads what isn't there yet. Answers what couldn't be used: a picture that changed at
    its source isn't the one that was labelled, so it is left out and named."""
    folder.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    for item in items:
        path = folder / item.filename
        if not item.url or (path.exists() and _shows(path.read_bytes(), item)):
            continue
        try:
            data = download(item.url)
        except OSError as error:
            problems.append(f"{item.id}: couldn't be downloaded ({error})")
        else:
            if _shows(data, item):
                path.write_bytes(data)
            else:
                problems.append(f"{item.id}: changed at its source; label it again")
        pause()
    return problems


def pixels_digest(data: bytes) -> str:
    """The checksum of the picture a file holds; empty when it holds none."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            picture = image.convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        return ""
    return _digest(f"{picture.width}x{picture.height}|".encode() + picture.tobytes())


def _shows(data: bytes, item: Item) -> bool:
    return pixels_digest(data) == item.pixels_sha256


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# Pictures and videos.


@dataclass(frozen=True, slots=True)
class Picture:
    pixels: Pixels
    phones: tuple[Box, ...]
    tags: frozenset[str]


@dataclass(frozen=True, slots=True)
class Clip:
    """A video to run the detector over, made or recorded."""

    id: str
    item: Item
    tags: frozenset[str]
    seen: tuple[Span, ...]
    frames: Callable[[], Iterator[tuple[Pixels, tuple[Box, ...]]]]
    """The picture at each look, with its phones' boxes where they are known."""
    recipe: str
    """What it is made of, for keeping the detector's answers."""
    shape: float = 0.75
    """The picture's height against its width."""


def open_photo(path: Path) -> Pixels:
    with Image.open(path) as image:
        picture = image.convert("RGB")
        if picture.width > WIDTH:
            height = round(picture.height * WIDTH / picture.width)
            picture = picture.resize((WIDTH, height), Image.Resampling.LANCZOS)
        return np.ascontiguousarray(np.asarray(picture, dtype=np.uint8))


def distance(box: Box, shape: float) -> str:
    """How far a phone is, from the longer side of its box against the picture's width. `shape`:
    the picture's height against its width, so a phone that stands is as near as one that lies."""
    longest = max(box[2], box[3] * shape)
    if longest > 0.25:
        return "near"
    return "middle" if longest > 0.1 else "far"


def _clipped(values: NDArray[np.floating[Any]]) -> Pixels:
    kept: Pixels = np.clip(values, 0, 255).astype(np.uint8)
    return kept


def dim(picture: Picture, rng: np.random.Generator) -> Picture:
    """An evening room: a quarter of the light, and the grain a webcam adds to make up for it."""
    dark = picture.pixels.astype(np.float32) * 0.25 + 6
    grain = rng.normal(0, 9, dark.shape).astype(np.float32)
    return replace(picture, pixels=_clipped(dark + grain), tags=picture.tags | {"dim"})


def hidden(picture: Picture, rng: np.random.Generator) -> Picture:
    """Something lies over 45 % of each phone, from one end: a hand, a cup, a sheet of paper."""
    height, width = picture.pixels.shape[:2]
    pixels = picture.pixels.copy()
    for left, top, box_width, box_height in picture.phones:
        x, y = round(left * width), round(top * height)
        w, h = max(2, round(box_width * width)), max(2, round(box_height * height))
        around = pixels[max(0, y - h // 4) : y + h + h // 4, max(0, x - w // 4) : x + w + w // 4]
        colour = np.median(around.reshape(-1, 3), axis=0)
        if w > h:
            x, w = x + round(0.55 * w), round(0.45 * w) + 4
        else:
            y, h = y + round(0.55 * h), round(0.45 * h) + 4
        spot = pixels[y : y + h, max(0, x - 4) : x + w]
        spot[:] = _clipped(colour + rng.normal(0, 6, spot.shape))
    return replace(picture, pixels=pixels, tags=picture.tags | {"partly_hidden"})


def blurred(picture: Picture) -> Picture:
    """The camera or the hand moves sideways by about 1.5 % of the picture while it is taken."""
    reach = max(3, round(0.015 * picture.pixels.shape[1]))
    padded = np.pad(picture.pixels.astype(np.float32), ((0, 0), (reach, 0), (0, 0)), "edge")
    total = np.cumsum(padded, axis=1)
    mean = (total[:, reach:] - total[:, :-reach]) / reach
    return replace(picture, pixels=_clipped(mean), tags=picture.tags | {"blurred"})


def far(picture: Picture, backdrop: Pixels, width_share: float) -> Picture:
    """The photo's first phone put on another desk, `width_share` of that picture wide or tall."""
    left, top, box_width, box_height = picture.phones[0]
    height, width = picture.pixels.shape[:2]
    margin_x, margin_y = 0.06 * box_width, 0.06 * box_height
    x0, y0 = max(0, round((left - margin_x) * width)), max(0, round((top - margin_y) * height))
    x1 = round((left + box_width + margin_x) * width)
    y1 = round((top + box_height + margin_y) * height)
    cut = Image.fromarray(picture.pixels[y0:y1, x0:x1])
    high, wide = backdrop.shape[:2]
    scale = width_share * wide / max(cut.width, cut.height)
    size = (max(4, round(cut.width * scale)), max(4, round(cut.height * scale)))
    small = np.asarray(cut.resize(size, Image.Resampling.LANCZOS), dtype=np.float32)
    # Its edge fades into the desk over a few pixels, as the cut would otherwise stand out.
    ramp = 0.06 * max(size)
    across = np.minimum(np.arange(size[0]) + 1, np.arange(size[0])[::-1] + 1)
    down = np.minimum(np.arange(size[1]) + 1, np.arange(size[1])[::-1] + 1)
    fade = np.clip(np.minimum(across[None, :], down[:, None]) / max(1.0, ramp), 0, 1)[..., None]
    x, y = round(0.62 * wide - size[0] / 2), round(0.72 * high - size[1] / 2)
    pixels = backdrop.astype(np.float32).copy()
    under = pixels[y : y + size[1], x : x + size[0]]
    under[:] = small * fade + under * (1 - fade)
    box = (x / wide, y / high, size[0] / wide, size[1] / high)
    tags = (picture.tags - {"partly_hidden"}) | {"far_made"}
    return Picture(_clipped(pixels), (box,), tags)


def film(
    picture: Picture, looks: int, rng: np.random.Generator
) -> Iterator[tuple[Pixels, tuple[Box, ...]]]:
    """A still camera's video of the picture: it drifts and breathes a little, the exposure
    wanders, and every frame has its own grain."""
    height, width = picture.pixels.shape[:2]
    phases = rng.uniform(0, 2 * math.pi, 4)
    for look in range(looks):
        at = look * LOOK_SECONDS
        zoom = 1.04 + 0.02 * math.sin(at / 4 + phases[0])
        wide, high = int(width / zoom), int(height / zoom)
        x = round((width - wide) / 2 * (1 + 0.8 * math.sin(at / 3 + phases[1])))
        y = round((height - high) / 2 * (1 + 0.8 * math.sin(at / 5 + phases[2])))
        light = 1 + 0.06 * math.sin(at / 2 + phases[3])
        frame = picture.pixels[y : y + high, x : x + wide].astype(np.float32) * light
        frame += rng.normal(0, 3, frame.shape).astype(np.float32)
        boxes = tuple(
            (
                (left * width - x) / wide,
                (top * height - y) / high,
                box_width * width / wide,
                box_height * height / high,
            )
            for left, top, box_width, box_height in picture.phones
        )
        yield np.ascontiguousarray(_clipped(frame)), boxes


def _rng(*parts: str) -> np.random.Generator:
    return np.random.default_rng(int(_digest("|".join(parts).encode())[:16], 16))


Maker = Callable[[Picture, np.random.Generator], Picture]


def _from_afar(backdrop: Pixels, share: float) -> Maker:
    return lambda picture, _: far(picture, backdrop, share)


def _makers(item: Item, backdrops: Sequence[Pixels]) -> dict[str, Maker]:
    makers: dict[str, Maker] = {"as_is": lambda picture, _: picture, "dim": dim}
    if not item.has_phone:
        return makers
    makers["blurred"] = lambda picture, _: blurred(picture)
    if "partly_hidden" in item.tags:
        return makers
    makers["hidden"] = hidden
    for index, share in enumerate(FAR_WIDTHS):
        if backdrops:
            behind = backdrops[(int(_digest(item.id.encode())[:6], 16) + index) % len(backdrops)]
            makers[f"far_{round(share * 100)}"] = _from_afar(behind, share)
    return makers


RECIPE = "1"
"""Raise it when the pictures are made differently: answers kept from before then don't count."""


def made_clips(items: Sequence[Item], folder: Path) -> list[Clip]:
    """The videos made from each photo. A phone comes far away only on backdrops of its own half
    of the set, so the two halves share no picture."""
    clips: list[Clip] = []
    for split in ("tune", "check"):
        photos = [item for item in items if item.split == split and item.kind == "photo"]
        backdrops = [open_photo(folder / p.filename) for p in photos if "backdrop" in p.tags]
        for item in photos:
            digest = pixels_digest((folder / item.filename).read_bytes())
            high, wide = open_photo(folder / item.filename).shape[:2]
            for name, make in _makers(item, backdrops).items():
                looks = PHONE_LOOKS if item.has_phone else CLEAN_LOOKS

                def frames(
                    item: Item = item, name: str = name, make: Maker = make, looks: int = looks
                ) -> Iterator[tuple[Pixels, tuple[Box, ...]]]:
                    rng = _rng(item.id, name)
                    photo = Picture(open_photo(folder / item.filename), item.phones, item.tags)
                    return film(make(photo, rng), looks, rng)

                tags = {*item.tags, name} - {"as_is", "backdrop"}
                if name == "hidden":
                    tags = (tags - {"hidden"}) | {"partly_hidden"}
                clips.append(
                    Clip(
                        f"{item.id}/{name}",
                        item,
                        frozenset(tags),
                        ((0.0, looks * LOOK_SECONDS),) if item.has_phone else (),
                        frames,
                        f"{RECIPE}|{digest}|{item.phones}|{name}|{looks}",
                        high / wide,
                    )
                )
    return clips


def recorded_clips(items: Sequence[Item], folder: Path, ffmpeg: str | None) -> list[Clip]:
    """The set's own videos, two looks a second."""
    recorded = [item for item in items if item.kind == "clip"]
    if recorded and ffmpeg is None:
        raise ManifestError("videos need ffmpeg: run `uv run hv ffmpeg`")
    clips: list[Clip] = []
    for item in recorded:
        path = folder / item.filename

        def frames(path: Path = path) -> Iterator[tuple[Pixels, tuple[Box, ...]]]:
            return ((pixels, ()) for pixels in _decoded(str(ffmpeg), path))

        with path.open("rb") as media:
            digest = hashlib.file_digest(media, "sha256").hexdigest()
        clips.append(Clip(item.id, item, item.tags, item.seen, frames, f"clip|{digest}"))
    return clips


def _decoded(ffmpeg: str, path: Path) -> Iterator[Pixels]:
    """A video's frames, two a second, one at a time: a whole interview doesn't fit in memory."""
    command = [
        *(ffmpeg, "-v", "error", "-i", str(path), "-an"),
        *("-vf", f"fps={1 / LOOK_SECONDS:g},scale='min({WIDTH},iw)':-2"),
        *("-f", "image2pipe", "-c:v", "ppm", "pipe:1"),
    ]
    read = 0
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:  # noqa: S603 (no shell)
        assert process.stdout is not None  # noqa: S101 (asked for above)
        # Each frame is a PPM: "P6", its width and height, and 255, each on its own line.
        while process.stdout.readline():
            width, height = (int(part) for part in process.stdout.readline().split())
            process.stdout.readline()
            data = process.stdout.read(3 * width * height)
            yield np.frombuffer(data, dtype=np.uint8).reshape(height, width, 3).copy()
            read += 1
    if read == 0:
        raise ManifestError(f"{path.name} has no picture that ffmpeg can read")


# Looking.


@dataclass(frozen=True, slots=True)
class Look:
    """What the detector found of phones in one frame."""

    best: float
    """The best phone score anywhere in the picture (0: none)."""
    hit: float
    """The best one that lies on a phone; the same as `best` where the boxes aren't known."""
    remote: bool = False
    """Whether anything was called a remote control, which it may have been taken for a phone
    without."""


def iou(a: Box, b: Box) -> float:
    across = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    down = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    both = max(0.0, across) * max(0.0, down)
    union = a[2] * a[3] + b[2] * b[3] - both
    return both / union if union > 0 else 0.0


def look(detections: Iterable[Detection], width: int, height: int, phones: Sequence[Box]) -> Look:
    from hirevion_vision_agent.watch import people_and_phones

    detections = list(detections)
    _, found = people_and_phones(detections, width, height, phone_min_score=0.0)
    best = hit = 0.0
    for phone in found:
        best = max(best, phone.score)
        box = (phone.x / width, phone.y / height, phone.width / width, phone.height / height)
        if any(iou(box, known) >= MATCH_IOU for known in phones):
            hit = max(hit, phone.score)
    remote = any(other.label == "remote" for other in detections)
    return Look(round(best, 4), round(hit if phones else best, 4), remote)


def look_through(
    clip: Clip, detect: Callable[[Pixels], list[Detection]], *, every: int = 1
) -> list[Look]:
    """The detector's answer to every look of `clip`, or to every other one with `every` 2."""
    found: list[Look] = []
    for pixels, phones in islice(clip.frames(), 0, None, every):
        height, width = pixels.shape[:2]
        found.append(look(detect(pixels), width, height, phones))
    return found


class Answers:
    """A detector's answers, kept beside the media: a second run costs seconds. `detector` says
    which one: its model and the labels it may use."""

    def __init__(self, path: Path, detector: str) -> None:
        self._path = path
        self._detector = detector
        self._kept: dict[str, list[tuple[float, float, bool]]] = {}
        if path.exists():
            self._kept = json.loads(path.read_text(encoding="utf-8"))

    def of(
        self, clip: Clip, detect: Callable[[Pixels], list[Detection]], *, every: int = 1
    ) -> list[Look]:
        """Every look's answer; with `every` 2, each second look's answer counts for two."""
        found = self.kept(clip, every=every)
        if found is None:
            self.keep(clip, look_through(clip, detect, every=every), every=every)
            found = self.kept(clip, every=every) or []
        return found

    def _key(self, clip: Clip, every: int) -> str:
        return _digest(f"{self._detector}|{clip.recipe}|{every}".encode())

    def kept(self, clip: Clip, *, every: int = 1) -> list[Look] | None:
        """The answers of an earlier run, or None."""
        kept = self._kept.get(self._key(clip, every))
        if kept is None:
            return None
        return [Look(best, hit, remote) for best, hit, remote in kept for _ in range(every)]

    def keep(self, clip: Clip, found: Sequence[Look], *, every: int = 1) -> None:
        self._kept[self._key(clip, every)] = [(s.best, s.hit, s.remote) for s in found]
        # Replaced whole: a run stopped half-way leaves the last good file.
        fresh = self._path.with_suffix(".new")
        fresh.write_text(json.dumps(self._kept), encoding="utf-8")
        fresh.replace(self._path)


# Scoring.


@dataclass(frozen=True, slots=True)
class Setting:
    score: float
    hold: float


@dataclass(frozen=True, slots=True)
class Result:
    """What one setting did on some videos."""

    phones: int
    """Stretches with a phone in view, long enough to report."""
    found: int
    false: int
    """Episodes with no phone in view, or on something else than the phone."""
    clean_hours: float
    """Video of ordinary desks and rooms without a phone; `false_clean` are the episodes in it."""
    false_clean: int
    alike_hours: float = 0.0
    """The same with a look-alike in view."""
    false_alike: int = 0

    @property
    def recall(self) -> float | None:
        return self.found / self.phones if self.phones else None

    @property
    def precision(self) -> float | None:
        reported = self.found + self.false
        return self.found / reported if reported else None

    @property
    def false_per_hour(self) -> float | None:
        return self.false_clean / self.clean_hours if self.clean_hours else None


class Ships(NamedTuple):
    """The two settings a watcher ships with (ADR-0112)."""

    possible: Setting
    """From here a sighting is kept with its picture for a person to look at."""
    sure: Setting
    """From here it counts as a phone: the candidate and the recruiter are told."""


def agent_episodes(looks: Sequence[Look], setting: Setting) -> list[Span]:
    """The vision agent's own rule over one video."""
    from hirevion_vision_agent.watch import HOLD_SECONDS, Ended, Watch

    watch = Watch(holds={**HOLD_SECONDS, "phone": setting.hold})
    spans: list[Span] = []
    for number, seen in enumerate(looks):
        for change in watch.update(number * LOOK_SECONDS, {"phone": seen.best >= setting.score}):
            if isinstance(change, Ended):
                spans.append((change.started_at, change.at))
    return spans + [(ended.started_at, ended.at) for ended in watch.close_all()]


def score(
    clips: Sequence[Clip],
    looks: dict[str, list[Look]],
    episodes: dict[str, list[Span]],
    setting: Setting,
) -> Result:
    phones = found = false = false_clean = false_alike = 0
    clean = alike = 0.0
    for clip in clips:
        spans = episodes[clip.id]
        if not clip.seen:
            seconds = len(looks[clip.id]) * LOOK_SECONDS
            false += len(spans)
            if clip.tags & set(LOOKALIKES):
                alike += seconds
                false_alike += len(spans)
            else:
                clean += seconds
                false_clean += len(spans)
            continue
        labels = [span for span in clip.seen if span[1] - span[0] >= setting.hold + SLACK_SECONDS]
        phones += len(labels)
        used: set[int] = set()
        for start, end in labels:
            for index, (began, ended) in enumerate(spans):
                over = began <= end + SLACK_SECONDS and ended >= start - SLACK_SECONDS
                if over and _on_the_phone(looks[clip.id], (began, ended), setting):
                    found += 1
                    used.add(index)
                    break
        false += len(spans) - len(used)
    return Result(phones, found, false, clean / 3600, false_clean, alike / 3600, false_alike)


def _on_the_phone(looks: Sequence[Look], span: Span, setting: Setting) -> bool:
    """Whether most of an episode's sightings lie on the phone, not on something beside it."""
    first, last = round(span[0] / LOOK_SECONDS), round(span[1] / LOOK_SECONDS)
    sightings = [seen for seen in looks[first : last + 1] if seen.best >= setting.score]
    return 2 * sum(seen.hit >= setting.score for seen in sightings) > len(sightings)


def choose(results: dict[Setting, Result]) -> Setting:
    """The rule of `MAX_FALSE_ALARMS_PER_HOUR`; when no setting keeps to it, the fewest false
    alarms come first."""

    def rank(entry: tuple[Setting, Result]) -> tuple[float, float, int, float, float]:
        setting, result = entry
        alarms = result.false_per_hour or 0.0
        over = alarms if alarms > MAX_FALSE_ALARMS_PER_HOUR else 0.0
        return over, -(result.recall or 0.0), result.false_alike, setting.hold, -setting.score

    return min(results.items(), key=rank)[0]


def tags_of(clip: Clip) -> list[str]:
    """The table rows a video counts in."""
    tags = sorted(clip.tags - {"far_15", "far_8", "far_made"})
    for name in ("far_15", "far_8"):
        if name in clip.tags:
            return [*tags, "middle" if name == "far_15" else "far"]
    if clip.item.phones:
        largest = max(clip.item.phones, key=lambda box: box[2] * box[3])
        return [*tags, distance(largest, clip.shape)]
    return tags


def desktop_episodes(
    root: Path, folder: Path, looks: dict[str, list[Look]], settings: Sequence[Setting]
) -> tuple[Ships, dict[Setting, dict[str, list[Span]]]]:
    """The desktop's own rules over every video (`scripts/phone-report.test.mjs`): the settings it
    ships with, and each setting's episodes. It looks once a second: every other look."""
    asked, told = folder / "phone-looks.json", folder / "phone-episodes.json"
    asked.write_text(
        json.dumps(
            {
                "settings": [{"score": s.score, "holdMs": s.hold * 1000} for s in settings],
                "clips": [
                    {"id": name, "looks": [seen.best for seen in found[::2]]}
                    for name, found in looks.items()
                ],
            }
        ),
        encoding="utf-8",
    )
    measure_desktop(
        root,
        "scripts/phone-report.test.mjs",
        {"HV_PHONE_LOOKS": str(asked), "HV_PHONE_REPORT": str(told)},
        told,
    )
    answer = json.loads(told.read_text(encoding="utf-8"))
    possible, sure = (
        Setting(float(one["score"]), one["holdMs"] / 1000)
        for one in (answer["shipped"]["possible"], answer["shipped"]["sure"])
    )
    episodes = {
        setting: {
            name: [(float(a), float(b)) for a, b in per_setting[index]]
            for name, per_setting in answer["episodes"].items()
        }
        for index, setting in enumerate(settings)
    }
    return Ships(possible, sure), episodes
