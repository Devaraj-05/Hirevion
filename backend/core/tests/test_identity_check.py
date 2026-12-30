"""The photos that show who takes an interview (Q124; ADR-0162): what is asked for, how a picture
is cleaned and sealed, and that no software compares anything."""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

import hirevion_core
from hirevion_core.access.errors import Invalid, TooLarge, Unavailable
from hirevion_core.governance.retention import CLASSES, validate
from hirevion_core.identity_check import rules, seal
from hirevion_core.interview_session.briefing import notice_items
from hirevion_core.interview_session.choices import with_choices

POLICY: dict[str, Any] = {
    "proctoring_level": "standard",
    "third_eye": "off",
    "recording": {"screen": True, "camera": True, "audio": True},
    "coding": {"enabled": False},
    "accommodations": [],
    "identity_check": {"mode": "photo_and_id", "documents": ["driving_licence", "voter_id"]},
}


def segment(marker: int, body: bytes) -> bytes:
    return bytes([0xFF, marker]) + (len(body) + 2).to_bytes(2, "big") + body


def jpeg(width: int = 1280, height: int = 720, *, extra: bytes = b"") -> bytes:
    """A JPEG as far as its structure goes; nothing here has to be looked at."""
    frame = b"\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\x01\x01\x11\x00"
    return (
        b"\xff\xd8"
        + segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
        + extra
        + segment(0xC0, frame)
        + segment(0xDA, b"\x01\x01\x00\x00\x3f\x00")
        + b"picture data"
        + b"\xff\xd9"
    )


def test_nothing_is_asked_for_until_the_organisation_chooses_it() -> None:
    assert rules.settings_of(None) == {"mode": "off", "accept_aadhaar": False}
    assert rules.settings_of({"mode": "everything"})["mode"] == "off"
    assert rules.mode_of({}) == "off" and rules.needed("off") == ()
    without = {key: value for key, value in POLICY.items() if key != "identity_check"}
    purposes = {item.purpose for item in notice_items(without)}
    assert not purposes & set(rules.PURPOSES)


def test_the_two_photos_are_two_consents_and_neither_is_required() -> None:
    items = {item.purpose: item for item in notice_items(POLICY)}
    for purpose in rules.PURPOSES:
        assert not items[purpose].required and items[purpose].group == "fair"
        assert "another way" in items[purpose].text
    assert "No software compares faces" in items["identity_photo"].text
    photo_only = {**POLICY, "identity_check": {"mode": "photo", "documents": []}}
    asked = {item.purpose for item in notice_items(photo_only)}
    assert "identity_photo" in asked and "identity_document" not in asked


def test_a_refusal_switches_off_what_was_refused_and_can_be_taken_back() -> None:
    no_id = with_choices(POLICY, {"identity_document"})
    assert rules.mode_of(no_id) == "photo" and rules.documents_of(no_id) == []
    neither = with_choices(no_id, {"identity_photo"})
    assert rules.mode_of(neither) == "off" and rules.asked_mode(neither) == "photo_and_id"
    assert with_choices(neither, set()) == POLICY


def test_a_picture_keeps_no_place_device_or_hidden_copy() -> None:
    exif = segment(0xE1, b"Exif\x00\x00 28.61N 77.20E, a phone, and a small copy")
    noted = segment(0xFE, b"a comment")
    cleaned, width, height = seal.clean_jpeg(jpeg(extra=exif + noted) + b"trailing data")
    assert (width, height) == (1280, 720)
    assert cleaned == jpeg()
    assert b"77.20E" not in cleaned and b"trailing" not in cleaned


@pytest.mark.parametrize(
    "data",
    [b"", b"\x89PNG\r\n\x1a\n", b"\xff\xd8", jpeg()[:-2], jpeg()[:30], b"\xff\xd8\xff\xc0\x00\x01"],
)
def test_anything_else_is_refused(data: bytes) -> None:
    with pytest.raises(Invalid, match="invalid-photo"):
        seal.clean_jpeg(data)


def test_size_limits() -> None:
    with pytest.raises(Invalid, match="photo-size"):
        seal.clean_jpeg(jpeg(width=160))
    with pytest.raises(TooLarge):
        seal.clean_jpeg(jpeg() + bytes(seal.MAX_PHOTO_BYTES))


def test_a_sealed_picture_opens_only_as_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    mine, other = uuid4(), uuid4()
    sealed = seal.seal(mine, b"a face")
    assert b"a face" not in sealed and seal.unseal(mine, sealed) == b"a face"
    assert seal.seal(mine, b"a face") != sealed  # a fresh nonce each time
    for photo_id, data in ((other, sealed), (mine, sealed[:-1] + b"\x00")):
        with pytest.raises(Unavailable):
            seal.unseal(photo_id, data)
    monkeypatch.setenv("HV_IDENTITY_PHOTOS_KEY", base64.b64encode(os.urandom(32)).decode())
    with pytest.raises(Unavailable, match="identity-photo-unreadable"):
        seal.unseal(mine, sealed)


def test_without_a_whole_key_nothing_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    for raw in ("not base64!", base64.b64encode(b"short").decode()):
        monkeypatch.setenv("HV_IDENTITY_PHOTOS_KEY", raw)
        with pytest.raises(Unavailable, match="identity-key-missing") as refused:
            seal.seal(uuid4(), b"a face")
        assert raw not in repr(vars(refused.value))


def test_kept_for_days_never_years() -> None:
    assert CLASSES["identity_photos"] == 7
    assert validate({"identity_photos": 30}) == {"identity_photos": 30}
    with pytest.raises(Invalid):
        validate({"identity_photos": 31})


def test_no_part_of_the_product_compares_faces_or_gives_the_photos_to_an_ai() -> None:
    """Who reads the pictures or the outcome is this list. The scoring, the reports, the agents
    and every AI call are not on it."""
    core = Path(hirevion_core.__file__).parent
    reads = re.compile(r"identity_check|IdentityPhoto|IdentityCheck|identity_photos?\b")
    found = {
        path.relative_to(core).as_posix()
        for path in core.rglob("*.py")
        if reads.search(path.read_text(encoding="utf-8"))
    }
    ours = {name for name in found if name.startswith("identity_check/")}
    assert ours == {f"identity_check/{name}.py" for name in ("rules", "seal", "service")} | (
        ours & {"identity_check/__init__.py"}
    )
    assert found - ours == {
        "candidate_portal/consent.py",  # taking the consent back deletes them
        "governance/retention.py",  # and so does time
        "interview_session/briefing.py",  # asks for the consents
        "interview_session/choices.py",
        "interview_session/conductor.py",  # the gate before the start
        "interviews/assignment.py",  # what a new interview asks for
        "models/__init__.py",
        "models/identity_check.py",
        "models/interview_config.py",
    }
    matching = re.compile(r"face_recognition|insightface|deepface|facenet|arcface|embed", re.I)
    for name in ours:
        assert not matching.search((core / name).read_text(encoding="utf-8")), name
