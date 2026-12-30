"""How a backup's files are locked: AES-256-GCM in pieces, so a file of any size is written and
read without holding it in memory.

Each file has a key of its own (HKDF over a random salt). Each piece is sealed with its number and
whether it is the last one, so a file that was cut short, put in another order or changed anywhere
doesn't open. The construction is STREAM (Hoang, Reyhanitabar, Rogaway, Vizár, 2015), as `age` and
Tink use it."""

from __future__ import annotations

import hashlib
import hmac
import os
import struct
from pathlib import Path
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"HVBAK1\x00\x00"
SALT = 32
PIECE = 1 << 20
TAG = 16


class Unreadable(Exception):
    """The file isn't a backup's, was changed or cut short, or was locked with another key."""


def _derive(key: bytes, salt: bytes, purpose: bytes) -> bytes:
    return HKDF(SHA256(), 32, salt, b"hirevion backup " + purpose).derive(key)


def fingerprint(key: bytes) -> str:
    """Names the key without giving it away: which one a backup needs."""
    return _derive(key, b"", b"fingerprint").hex()[:16]


def file_name(key: bytes, sha256: str) -> str:
    """What a stored file is called: the same for the same content, and telling nothing to who
    doesn't have the key (a plain hash would confirm a guess of what is in it)."""
    return hmac.new(_derive(key, b"", b"names"), sha256.encode(), hashlib.sha256).hexdigest()


def _nonce(number: int, last: bool) -> bytes:
    return b"\x00\x00\x00" + struct.pack(">Q", number) + (b"\x01" if last else b"\x00")


def _pieces(source: BinaryIO, size: int) -> list[bytes]:
    """The next piece, and the one after it (empty at the end)."""
    first = source.read(size)
    return [first, source.read(size) if len(first) == size else b""]


def lock(key: bytes, plain: Path, sealed: Path) -> None:
    salt = os.urandom(SALT)
    header = MAGIC + salt
    cipher = AESGCM(_derive(key, salt, b"file"))
    with plain.open("rb") as source, sealed.open("wb") as out:
        out.write(header)
        piece, following = _pieces(source, PIECE)
        number = 0
        while True:
            last = not following
            out.write(cipher.encrypt(_nonce(number, last), piece, header))
            if last:
                return
            piece = following
            following = source.read(PIECE) if len(piece) == PIECE else b""
            number += 1


def unlock(key: bytes, sealed: Path, plain: Path) -> None:
    """Writes the opened file to `plain`, which is removed again when anything is wrong."""
    try:
        with sealed.open("rb") as source, plain.open("wb") as out:
            header = source.read(len(MAGIC) + SALT)
            if len(header) != len(MAGIC) + SALT or not header.startswith(MAGIC):
                raise Unreadable(f"{sealed.name} isn't a locked backup file")
            cipher = AESGCM(_derive(key, header[len(MAGIC) :], b"file"))
            piece, following = _pieces(source, PIECE + TAG)
            number = 0
            while True:
                last = not following
                try:
                    out.write(cipher.decrypt(_nonce(number, last), piece, header))
                except InvalidTag as error:
                    raise Unreadable(
                        f"{sealed.name} was changed, cut short or locked with another key"
                    ) from error
                if last:
                    return
                piece = following
                following = source.read(PIECE + TAG) if len(piece) == PIECE + TAG else b""
                number += 1
    except Unreadable:
        plain.unlink(missing_ok=True)
        raise


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while piece := source.read(PIECE):
            digest.update(piece)
    return digest.hexdigest()
