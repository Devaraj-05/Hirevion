"""The pictures at rest: cleaned, then sealed with AES-256-GCM under `HV_IDENTITY_PHOTOS_KEY`.

Storage encrypts its disks too; this is on top, so that a copy of the storage, or a link to a file
in it, shows nobody's face or ID. The picture's own id is the associated data, so a sealed file
can't be passed off as another picture.
"""

from __future__ import annotations

import base64
import binascii
import os
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from hirevion_core.access.errors import Invalid, TooLarge, Unavailable
from hirevion_core.settings import repo_env_file

MAX_PHOTO_BYTES = 700 * 1024
"""What fits, in base64, in the API's 1 MiB body: a 1920x1080 JPEG of a webcam is about half."""
MIN_WIDTH, MIN_HEIGHT, MAX_SIDE = 320, 240, 4096
_NONCE = 12
_PURPOSE = b"identity-photo:"
# Start of frame, in any coding but the ones that aren't frames (DHT, JPG, DAC).
_FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
# Kept: JFIF's density (APP0) and Adobe's colour marker (APP14). The rest of the application
# segments and the comments can hold where, when and with what a picture was taken.
_DROPPED = (frozenset(range(0xE0, 0xF0)) - {0xE0, 0xEE}) | {0xFE}


class IdentityPhotoSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HV_", extra="ignore", hide_input_in_errors=True)

    identity_photos_key: SecretStr = SecretStr("")
    """32 random bytes, base64. Losing it loses the pictures, which are short-lived anyway."""


def photos_key() -> bytes:
    raw = IdentityPhotoSettings(
        _env_file=repo_env_file()  # type: ignore[call-arg]
    ).identity_photos_key.get_secret_value()
    try:
        key = base64.b64decode(raw, validate=True) if raw else b""
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != 32:
        raise Unavailable(
            "identity-key-missing",
            "Photos can't be kept safely: HV_IDENTITY_PHOTOS_KEY isn't set on this server",
        )
    return key


def seal(photo_id: UUID, picture: bytes) -> bytes:
    nonce = os.urandom(_NONCE)
    return nonce + AESGCM(photos_key()).encrypt(nonce, picture, _PURPOSE + photo_id.bytes)


def unseal(photo_id: UUID, sealed: bytes) -> bytes:
    try:
        return AESGCM(photos_key()).decrypt(
            sealed[:_NONCE], sealed[_NONCE:], _PURPOSE + photo_id.bytes
        )
    except InvalidTag as error:
        raise Unavailable(
            "identity-photo-unreadable", "This photo can't be read (the server's key changed)"
        ) from error


def _bad() -> Invalid:
    return Invalid("invalid-photo", "Send a JPEG picture", field="image")


def clean_jpeg(data: bytes) -> tuple[bytes, int, int]:
    """The picture without what a camera writes beside it (place, time, device, a small copy of
    the uncovered picture), and its width and height. Refuses anything that isn't a JPEG."""
    if len(data) > MAX_PHOTO_BYTES:
        raise TooLarge("photo-too-large", "A photo is at most 700 KB")
    if data[:2] != b"\xff\xd8":
        raise _bad()
    kept = bytearray(data[:2])
    size: tuple[int, int] | None = None
    at = 2
    while True:
        if at + 4 > len(data) or data[at] != 0xFF:
            raise _bad()
        marker = data[at + 1]
        if marker == 0xFF:  # padding before a marker
            at += 1
            continue
        length = int.from_bytes(data[at + 2 : at + 4], "big")
        end = at + 2 + length
        if length < 2 or end > len(data):
            raise _bad()
        if marker in _FRAMES:
            if length < 8:
                raise _bad()
            size = (
                int.from_bytes(data[at + 7 : at + 9], "big"),
                int.from_bytes(data[at + 5 : at + 7], "big"),
            )
        if marker not in _DROPPED:
            kept += data[at:end]
        at = end
        if marker == 0xDA:  # the picture itself, up to its end; whatever follows it is dropped
            finish = data.rfind(b"\xff\xd9", at)
            if finish < 0:
                raise _bad()
            kept += data[at : finish + 2]
            break
    if size is None:
        raise _bad()
    width, height = size
    if width < MIN_WIDTH or height < MIN_HEIGHT or max(size) > MAX_SIDE:
        raise Invalid(
            "photo-size", f"A photo is at least {MIN_WIDTH}x{MIN_HEIGHT} pixels", field="image"
        )
    return bytes(kept), width, height
