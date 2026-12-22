"""`hv eval-vision` (C9): the labelled set's rules, the pictures made from it, the scoring and the
rule that chooses a setting. The photos aren't in git, so the detector itself runs only in the
command; here its answers are given."""

import io
import json
import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from hirevion_devcli import vision_eval as ev
from hirevion_devcli import vision_report as report
from hirevion_devcli.vision_eval import Clip, Item, Look, ManifestError, Result, Setting
from hirevion_interview_simulator import media
from hirevion_vision_agent.watch import (
    HOLD_SECONDS,
    PHONE_MIN_SCORE,
    PHONE_SURE_SCORE,
    PHONE_SURE_SECONDS,
    Detection,
    Started,
    Surer,
    Watch,
)

REPO = Path(__file__).resolve().parents[3]
SHIPPED = Setting(PHONE_MIN_SCORE, HOLD_SECONDS["phone"])
SURE = Setting(PHONE_SURE_SCORE, PHONE_SURE_SECONDS)


def entry(**fields: Any) -> dict[str, Any]:
    return {
        "id": "one",
        "kind": "photo",
        "split": "tune",
        "tags": ["on_desk"],
        "phones": [[0.4, 0.4, 0.2, 0.3]],
        "file": "one.png",
        "source": "made for this test",
        "licence": "CC0",
        "consent": "nobody in it",
        **fields,
    }


def manifest(*entries: dict[str, Any]) -> list[Item]:
    return ev.parse_manifest(json.dumps({"items": list(entries)}))


# The labelled set.


def test_the_starting_set_says_where_every_photo_is_from() -> None:
    items = ev.parse_manifest((REPO / "docs/evals/vision-set.json").read_text(encoding="utf-8"))
    free = {"CC0", "Public domain", "CC BY 2.0", "CC BY 3.0", "CC BY 4.0"}
    assert {item.licence for item in items} <= free
    assert all(item.source.startswith("https://commons.wikimedia.org/wiki/") for item in items)
    assert all(item.author and item.url and item.pixels_sha256 for item in items)
    for split in ("tune", "check"):
        half = [item for item in items if item.split == split]
        tags = {tag for item in half for tag in item.tags}
        assert {"in_hand", "on_desk", "remote", "calculator", "wallet", "backdrop"} <= tags
        assert sum(item.has_phone for item in half) >= 10


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({"consent": " "}, "consent is missing"),
        ({"source": ""}, "source is missing"),
        ({"licence": ""}, "licence is missing"),
        ({"tags": ["shiny"]}, "unknown tags: shiny"),
        ({"phones": [[0.9, 0.4, 0.2, 0.3]]}, "inside the picture"),
        ({"tags": ["remote"]}, "look-alikes"),
        ({"file": "../secret.png"}, "inside the media folder"),
        ({"url": "http://example.test/one.jpg", "pixels_sha256": "0" * 64}, "https"),
        ({"url": "https://example.test/one.jpg"}, "pixels_sha256"),
        ({"split": "both"}, "tune or check"),
        ({"seen": [[1, 2]]}, "a photo has phones"),
    ],
)
def test_an_entry_that_breaks_a_rule_is_named(fields: dict[str, Any], why: str) -> None:
    with pytest.raises(ManifestError, match="entry one: ") as error:
        manifest(entry(**fields))
    assert why in str(error.value)


def test_an_id_is_used_once_and_a_set_has_entries() -> None:
    with pytest.raises(ManifestError, match="used twice"):
        manifest(entry(), entry())
    with pytest.raises(ManifestError, match="empty"):
        ev.parse_manifest('{"items": []}')
    with pytest.raises(ManifestError, match="not a labelled set"):
        ev.parse_manifest("[]")


def test_a_photo_that_changed_at_its_source_is_left_out(tmp_path: Path) -> None:
    def png(shade: int, **metadata: Any) -> bytes:
        made = io.BytesIO()
        Image.new("RGB", (8, 8), (shade, 0, 0)).save(made, "PNG", **metadata)
        return made.getvalue()

    good, changed = png(10, dpi=(72, 72)), png(200)
    sha = ev.pixels_digest(png(10))  # the same picture in a file with other metadata
    assert good != png(10)
    url = "https://example.test/{}.jpg"
    items = manifest(
        *(
            entry(id=name, url=url.format(name), pixels_sha256=sha, file="")
            for name in ("a", "b", "c")
        )
    )
    asked: list[str] = []

    def download(address: str) -> bytes:
        asked.append(address)
        if address.endswith("c.jpg"):
            raise OSError("not found")
        return good if address.endswith("a.jpg") else changed

    problems = ev.fetch(items, tmp_path, download, pause=lambda: None)
    assert [path.name for path in tmp_path.iterdir()] == ["a.jpg"]
    assert problems[0] == "b: changed at its source; label it again"
    assert problems[1].startswith("c: couldn't be downloaded")
    ev.fetch(items, tmp_path, download, pause=lambda: None)
    assert len(asked) == 5  # what is there already isn't asked for again


# The pictures.


@pytest.fixture
def photo() -> ev.Picture:
    """A dark phone on a light desk."""
    pixels = np.full((400, 600, 3), 200, dtype=np.uint8)
    pixels[160:280, 240:360] = 20
    return ev.Picture(pixels, ((0.4, 0.4, 0.2, 0.3),), frozenset({"on_desk"}))


def test_the_made_pictures_keep_their_labels(photo: ev.Picture) -> None:
    rng = np.random.default_rng(1)
    dim = ev.dim(photo, rng)
    assert dim.pixels.mean() < 0.4 * photo.pixels.mean() and "dim" in dim.tags
    hidden = ev.hidden(photo, rng)
    assert abs(int(hidden.pixels[170:200, 260:340].mean()) - 20) < 5  # one end still shows
    assert hidden.pixels[262:278, 260:340].mean() > 100  # the other is covered
    moving = ev.blurred(photo)
    assert moving.pixels.shape == photo.pixels.shape
    assert 40 < moving.pixels[200, 243].mean() < 190  # its edge is smeared
    desk = np.full((450, 800, 3), 120, dtype=np.uint8)
    small = ev.far(photo, desk, 0.08)
    [box] = small.phones
    assert ev.distance(box, 450 / 800) == "far" and "far_made" in small.tags
    lying, standing = (0.1, 0.1, 0.2, 0.1), (0.1, 0.1, 0.05, 0.2 * 800 / 450)
    assert ev.distance(lying, 450 / 800) == ev.distance(standing, 450 / 800) == "middle"
    x, y = round((box[0] + box[2] / 2) * 800), round((box[1] + box[3] / 2) * 450)
    assert small.pixels[y, x].mean() < 60 and small.pixels[20, 20].mean() == 120


def test_a_video_moves_and_its_boxes_move_with_it(photo: ev.Picture) -> None:
    frames = list(ev.film(photo, 6, np.random.default_rng(2)))
    assert len(frames) == 6
    assert len({boxes[0] for _, boxes in frames}) == 6
    for pixels, [box] in frames:
        height, width = pixels.shape[:2]
        x, y = round((box[0] + box[2] / 2) * width), round((box[1] + box[3] / 2) * height)
        assert pixels[y, x].mean() < 60  # the phone is where its box says
    again = list(ev.film(photo, 6, np.random.default_rng(2)))
    assert all(np.array_equal(a[0], b[0]) for a, b in zip(frames, again, strict=True))


def test_the_two_halves_of_the_set_share_no_picture(tmp_path: Path) -> None:
    for name in ("one", "two", "desk_a", "desk_b"):
        shade = {"one": 10, "two": 20, "desk_a": 90, "desk_b": 180}[name]
        Image.new("RGB", (320, 200), (shade, shade, shade)).save(tmp_path / f"{name}.png")
    desk: dict[str, Any] = {"tags": ["other_object", "backdrop"], "phones": []}
    items = manifest(
        entry(id="one", file="one.png"),
        entry(id="two", file="two.png", split="check"),
        entry(id="desk_a", file="desk_a.png", **desk),
        entry(id="desk_b", file="desk_b.png", split="check", **desk),
    )
    clips = {clip.id: clip for clip in ev.made_clips(items, tmp_path)}
    assert set(clips) == {
        *(f"{name}/{made}" for name in ("one", "two") for made in ("as_is", "dim", "blurred")),
        *(f"{name}/{made}" for name in ("one", "two") for made in ("hidden", "far_15", "far_8")),
        *(f"{name}/{made}" for name in ("desk_a", "desk_b") for made in ("as_is", "dim")),
    }
    for name, shade in (("one", 90), ("two", 180)):
        pixels, _ = next(clips[f"{name}/far_8"].frames())
        assert abs(float(pixels[:40, :40].mean()) - shade) < 12  # its own half's desk
    assert ev.tags_of(clips["one/hidden"]) == ["on_desk", "partly_hidden", "middle"]
    assert ev.tags_of(clips["one/far_8"]) == ["on_desk", "far"]


@pytest.mark.skipif(media.find_ffmpeg() is None, reason="ffmpeg isn't installed: `hv ffmpeg`")
def test_a_recording_is_looked_at_twice_a_second(tmp_path: Path) -> None:
    ffmpeg = media.find_ffmpeg()
    assert ffmpeg is not None
    (tmp_path / "room.webm").write_bytes(media.segment(ffmpeg, "camera", 1).data)
    room = entry(kind="clip", file="room.webm", phones=[], seen=[[1, 5]])
    [clip] = ev.recorded_clips(manifest(room), tmp_path, ffmpeg)
    frames = list(clip.frames())
    assert 11 <= len(frames) <= 13  # six seconds
    assert np.allclose(frames[3][0][100, 100], (0, 128, 0), atol=12)
    assert clip.seen == ((1.0, 5.0),)
    with pytest.raises(ManifestError, match="hv ffmpeg"):
        ev.recorded_clips(manifest(room), tmp_path, None)


# What was found.


def phone(x: float, score: float) -> Detection:
    return Detection("cell phone", score, x, 160, 120, 120)


def test_a_look_tells_a_phone_from_something_beside_it() -> None:
    boxes = ((0.4, 0.4, 0.2, 0.3),)
    beside = [phone(240, 0.5), phone(20, 0.9), Detection("remote", 0.4, 0, 0, 9, 9)]
    assert ev.look(beside, 600, 400, boxes) == Look(0.9, 0.5, True)
    assert ev.look([phone(20, 0.9)], 600, 400, boxes) == Look(0.9, 0.0)
    assert ev.look([phone(20, 0.9)], 600, 400, ()) == Look(0.9, 0.9)
    assert ev.look([Detection("person", 0.9, 0, 0, 9, 9)], 600, 400, boxes) == Look(0.0, 0.0)


def test_the_detectors_answers_are_kept(tmp_path: Path) -> None:
    frames = [(np.zeros((4, 4, 3), dtype=np.uint8), ())] * 4
    clip = Clip("c", manifest(entry())[0], frozenset(), (), lambda: iter(frames), "recipe")
    asked = 0

    def detect(_: ev.Pixels) -> list[Detection]:
        nonlocal asked
        asked += 1
        return [Detection("cell phone", 0.6, 0, 0, 2, 2)]

    path = tmp_path / "answers.json"
    assert ev.Answers(path, "model").of(clip, detect) == [Look(0.6, 0.6)] * 4
    assert ev.Answers(path, "model").of(clip, detect) == [Look(0.6, 0.6)] * 4
    assert asked == 4
    # A detector that looks at every other frame, and another detector, have their own answers.
    assert len(ev.Answers(path, "model").of(clip, detect, every=2)) == 4
    assert asked == 6
    ev.Answers(path, "other labels").of(clip, detect)
    assert asked == 10


def clip(name: str, tags: Sequence[str], seen: Sequence[ev.Span] = (), split: str = "tune") -> Clip:
    phones = [[0.4, 0.4, 0.2, 0.3]] if seen else []
    item = manifest(entry(id=name, tags=list(tags), phones=phones, split=split))[0]
    return Clip(name, item, item.tags, tuple(seen), lambda: iter(()), name)


def test_scoring_counts_phones_false_alarms_and_look_alikes_apart() -> None:
    clips = [
        clip("held", ["in_hand"], [(0, 10)]),
        clip("missed", ["in_hand"], [(0, 10)]),
        clip("beside", ["on_desk"], [(0, 10)]),
        clip("glimpse", ["on_desk"], [(0, 1)]),
        clip("desk", ["other_object"]),
        clip("calculator", ["calculator"]),
    ]
    sure, nothing = [Look(0.9, 0.9)] * 20, [Look(0.0, 0.0)] * 20
    looks = {
        "held": sure,
        "missed": nothing,
        "beside": [Look(0.9, 0.0)] * 20,  # something else in the picture was called a phone
        "glimpse": [*sure[:2], *nothing[:18]],
        "desk": nothing * 9,
        "calculator": sure * 9,
    }
    episodes = {name: ev.agent_episodes(found, SHIPPED) for name, found in looks.items()}
    result = ev.score(clips, looks, episodes, SHIPPED)
    assert (result.phones, result.found) == (3, 1)  # a glimpse is shorter than the hold
    assert result.false == 2 and result.precision == pytest.approx(1 / 3)
    assert result.false_per_hour == 0 and result.clean_hours == pytest.approx(90 / 3600)
    assert result.false_alike == 1 and result.alike_hours == pytest.approx(90 / 3600)


def test_the_rule_takes_the_most_phones_within_the_false_alarms_allowed() -> None:
    def result(found: int, false: int, alike: int = 0) -> Result:
        return Result(10, found, false + alike, 2.0, false, 1.0, alike)

    loose, middle, strict = Setting(0.3, 2), Setting(0.5, 2), Setting(0.7, 2)
    assert ev.choose({loose: result(9, 3), middle: result(8, 2), strict: result(5, 0)}) == middle
    # Of equals: the fewest look-alikes, the shorter hold, the higher score.
    assert ev.choose({loose: result(8, 1, 4), middle: result(8, 1, 2)}) == middle
    assert ev.choose({Setting(0.5, 3): result(8, 1), middle: result(8, 1)}) == middle
    assert ev.choose({loose: result(8, 1), middle: result(8, 1)}) == middle
    # When none keeps to it, the fewest false alarms, not the most phones.
    assert ev.choose({loose: result(9, 9), strict: result(2, 4)}) == strict


def test_the_report_says_before_after_and_what_it_cant_show() -> None:
    clips = [
        clip("held", ["in_hand"], [(0, 10)]),
        clip("desk", ["other_object"]),
        clip("held2", ["in_hand"], [(0, 10)], split="check"),
        clip("remote2", ["remote"], split="check"),
    ]
    looks = {
        "held": [Look(0.6, 0.6)] * 20,
        "desk": [Look(0.0, 0.0)] * 20,
        "held2": [Look(0.6, 0.6)] * 20,
        "remote2": [Look(0.0, 0.0, True)] * 20,
    }
    before = {**looks, "remote2": [Look(0.6, 0.6)] * 20}
    ships = ev.Ships(SHIPPED, SURE)
    tried = report.settings(*ships)
    found = {s: {name: ev.agent_episodes(seen, s) for name, seen in looks.items()} for s in tried}
    was = report.BEFORE["third_eye"]
    then = {name: ev.agent_episodes(seen, was) for name, seen in before.items()}
    swept = report.sweep(clips, looks, found, ships, (was, before, then))
    assert swept.before["check"].false_alike == 1
    assert swept.results["check"][SHIPPED].false_alike == 0
    text = report.render(
        report.Report(
            [c.item for c in clips], clips, looks, dict.fromkeys(report.WATCHERS, swept), 9
        ),
        name="set.json",
    )
    assert "| The phone's camera (vision agent), before: score 0.40, held 2 s |" in text
    assert "counts as a phone: score 0.60, held 4 s | 1 of 1 (100%)" in text
    assert "| In a hand | 2 of 2 (100%) | 2 of 2 (100%) |" in text
    assert "| Remote control | 0 min | 0 | 0 |" in text
    assert "What was wrongly counted as a phone: nothing." in text
    assert all(limit in text for limit in ev.LIMITS)


def test_what_the_watch_counts_as_a_phone_is_what_was_measured() -> None:
    """The report measures the stricter setting on its own; the agent runs it beside the lower
    one. They must find the same phones."""
    rng = random.Random(7)  # noqa: S311 (made-up scores)
    for _ in range(200):
        steady, looks = rng.choice([0.0, 0.5, 0.65, 0.8]), []
        for _ in range(400):
            if rng.random() < 0.05:
                steady = rng.choice([0.0, 0.0, 0.5, 0.65, 0.8])
            looks.append(max(0.0, steady + rng.uniform(-0.1, 0.1)))
        measured = ev.agent_episodes([Look(one, one) for one in looks], SURE)
        watch, counted = Watch(), 0
        for number, one in enumerate(looks):
            flags = {"phone": one >= SHIPPED.score}
            for change in watch.update(number * 0.5, flags, sure_phone=one >= SURE.score):
                counted += isinstance(change, Surer) or (
                    isinstance(change, Started) and change.sure
                )
        assert counted == len(measured)


def test_both_watchers_let_the_detector_say_the_same() -> None:
    """The measurement runs the agent's detector for both, so the desktop's labels must be the
    agent's."""
    from hirevion_vision_agent.detector import LABELS

    source = REPO / "ai-interviewer-desktop/src/vision/phone-watch.ts"
    line = next(
        line
        for line in source.read_text(encoding="utf-8").splitlines()
        if line.startswith("export const PHONE_LABELS")
    )
    assert json.loads(line.partition("= ")[2].rstrip(";")) == LABELS
