"""Seeded fuzzing of the parsers that read untrusted input (SP-23 "parser fuzzing", ADR-0066).

Each case mutates valid seeds or builds random structures, and checks that the parser either
answers or refuses with its own error: never another exception (a 500), and never an answer that
breaks its promise. The seed is fixed, so a run is repeatable and a failure names the seed and
the iteration. `HV_FUZZ_SEED` and `HV_FUZZ_RUNS` explore further locally:

    HV_FUZZ_SEED=7 HV_FUZZ_RUNS=20 uv run pytest -q backend/core/tests/test_parser_fuzz.py
"""

import base64
import binascii
import inspect
import io
import json
import math
import os
import random
import re
import string
import time
import zipfile
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from hirevion_core.branding import logo_type
from hirevion_core.candidate_access.dpop import DpopError, MemoryReplayCache, check_proof
from hirevion_core.documents.archive import ArchiveContents, entries
from hirevion_core.documents.files import DocumentRejected, check, sniff
from hirevion_core.documents.text import ExtractedText, extract
from hirevion_core.integrations import adapters
from hirevion_core.integrations.adapters import PROVIDERS, validate
from hirevion_core.integrations.model import AdapterError
from hirevion_core.integrations.net import check_shape

SEED = int(os.environ.get("HV_FUZZ_SEED", "20261202"))
RUNS = max(1, int(os.environ.get("HV_FUZZ_RUNS", "1")))


def rng_for(name: str) -> random.Random:
    return random.Random(f"{SEED}:{name}")  # noqa: S311 - a repeatable fuzzer, not a secret


def mutate(rng: random.Random, data: bytes) -> bytes:
    """A few random edits: flipped bits, inserted noise, cut or repeated slices, truncation."""
    out = bytearray(data)
    for _ in range(rng.randint(1, 8)):
        op = rng.randrange(5)
        if op == 0 and out:
            i = rng.randrange(len(out))
            out[i] ^= 1 << rng.randrange(8)
        elif op == 1:
            i = rng.randrange(len(out) + 1)
            out[i:i] = rng.randbytes(rng.randint(1, 16))
        elif op == 2 and out:
            i = rng.randrange(len(out))
            del out[i : i + rng.randint(1, 64)]
        elif op == 3 and out:
            del out[rng.randrange(len(out)) :]
        elif op == 4 and out:
            i = rng.randrange(len(out))
            out[i:i] = out[i : i + rng.randint(1, 64)]
    return bytes(out)


# Uploads: type checks, text extraction and archives.


@pytest.fixture
def seeds(make_pdf: Callable[..., bytes], make_docx: Callable[..., bytes]) -> dict[str, bytes]:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("a/resume.docx", make_docx("Asha Rao", "Python developer"))
        bundle.writestr("b/resume.txt", "Ravi Kumar\nGo developer\n")
    return {
        "pdf": make_pdf("Asha Rao", "Skills: Python, SQL"),
        "docx": make_docx("Asha Rao", "Skills: Python, SQL"),
        "txt": b"Asha Rao\nSkills: Python, SQL\n",
        "zip": archive.getvalue(),
    }


ALL_KINDS = {"pdf", "docx", "txt", "zip", "png", "jpeg", "tiff"}


def test_an_upload_is_typed_from_its_bytes_or_refused(seeds: dict[str, bytes]) -> None:
    rng = rng_for("check")
    sources = list(seeds.values())
    for i in range(400 * RUNS):
        noise = rng.random() < 0.1
        data = rng.randbytes(rng.randint(0, 256)) if noise else mutate(rng, rng.choice(sources))
        try:
            kind = check(data, ALL_KINDS)
        except DocumentRejected:
            continue
        assert kind == sniff(data), (SEED, i)


@pytest.mark.parametrize(("kind", "runs"), [("pdf", 120), ("docx", 150), ("txt", 300)])
def test_text_is_extracted_or_the_file_refused(
    seeds: dict[str, bytes], kind: str, runs: int
) -> None:
    rng = rng_for(f"extract:{kind}")
    for i in range(runs * RUNS):
        data = mutate(rng, seeds[kind])
        try:
            found = extract(data, kind)
        except DocumentRejected:
            continue
        assert isinstance(found, ExtractedText) and isinstance(found.text, str), (SEED, kind, i)


def test_an_archive_is_listed_or_refused(seeds: dict[str, bytes]) -> None:
    rng = rng_for("archive")
    for i in range(300 * RUNS):
        try:
            contents = entries(mutate(rng, seeds["zip"]))
        except DocumentRejected:
            continue
        assert isinstance(contents, ArchiveContents), (SEED, i)
        for entry in contents.entries:
            assert entry.kind == sniff(entry.data), (SEED, i, entry.name)


# Branding: a logo's type comes from its bytes.

SIGNATURES = {
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
}


def test_a_logo_type_is_read_from_the_bytes_alone() -> None:
    rng = rng_for("logo")
    prefixes = [*SIGNATURES.values(), b"RIFF\x00\x00\x00\x00WEBP", b"<svg", b"GIF89a", b""]
    for i in range(2000 * RUNS):
        prefix = rng.choice(prefixes)
        data = prefix[: rng.randint(0, len(prefix))] + rng.randbytes(rng.randint(0, 24))
        found = logo_type(data)
        if found == "image/webp":
            assert data[:4] == b"RIFF" and data[8:12] == b"WEBP", (SEED, i)
        elif found is not None:
            assert data.startswith(SIGNATURES[found]), (SEED, i)


# Integrations: an ATS base URL and each vendor's settings.

URL_PIECES: dict[str, list[str]] = {
    "scheme": ["https", "https", "http", "HTTPS", "ftp", "javascript", "file", "", "ht\ttp"],
    "slashes": ["://", "://", ":", ":///", "//"],
    "userinfo": ["", "", "", "user@", "user:pw@", ":@", "@"],
    "host": [
        "ats.example.com",
        "127.0.0.1",
        "[::1]",
        "[",
        "]",
        "[::1",
        "exa mple.com",
        "例え.jp",
        "%2e%2e",
        "",
        "a" * 300,
        "0x7f.1",
    ],
    "port": ["", "", ":443", ":0", ":99999", ":abc", ":-1", ":"],
    "path": ["", "/", "/v1/", "/../..", "/%00", "/a b"],
    "tail": ["", "", "", "?x=1", "#f", "?", "#", "\n", " ", "\r\n", "\x00"],
}


def random_url(rng: random.Random) -> str:
    return "".join(rng.choice(choices) for choices in URL_PIECES.values())


def test_an_ats_base_url_is_accepted_only_in_a_safe_shape() -> None:
    rng = rng_for("ats-url")
    for i in range(3000 * RUNS):
        url = random_url(rng)
        allow_private = rng.random() < 0.5
        try:
            shaped = check_shape(url, allow_private=allow_private)
        except AdapterError:
            continue
        parts = urlsplit(shaped)
        assert parts.scheme in ("https", "http") and parts.hostname, (SEED, i, url)
        assert allow_private or parts.scheme == "https", (SEED, i, url)
        assert not (parts.username or parts.password or parts.query or parts.fragment), url
        assert not any(c.isspace() or ord(c) < 32 or c == "\x7f" for c in shaped), (SEED, i, url)
        assert parts.port is None or 0 < parts.port < 65536, (SEED, i, url)


def setting_keys() -> list[str]:
    """Every setting name a vendor's checks read, so random settings hit the real ones."""
    source = "".join(
        inspect.getsource(module)
        for name, module in vars(adapters).items()
        if inspect.ismodule(module) and module.__name__.startswith(adapters.__name__ + ".")
    )
    names = set(re.findall(r"""config(?:\.get\(|\[)["'](\w+)["']""", source))
    return sorted(names | {"base_url", "unknown"})


SCALARS: list[Any] = [
    None,
    True,
    False,
    0,
    -1,
    2**63,
    1.5,
    math.nan,
    "",
    "x",
    "https://ats.example.com",
    "https://ats.example.com:abc",
    "http://127.0.0.1",
    "[",
    "a" * 2000,
    "ünïcödé",
]


def random_value(rng: random.Random, keys: list[str], depth: int = 0) -> Any:
    if depth < 3:
        pick = rng.random()
        if pick < 0.15:
            return [random_value(rng, keys, depth + 1) for _ in range(rng.randint(0, 4))]
        if pick < 0.3:
            return {
                rng.choice(keys): random_value(rng, keys, depth + 1)
                for _ in range(rng.randint(0, 4))
            }
    return rng.choice(SCALARS)


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_vendor_settings_are_checked_or_refused_and_stay_stable(provider: str) -> None:
    """Refused with `AdapterError` or accepted; once accepted, checking again changes nothing
    (stored settings are checked again at every sync)."""
    rng = rng_for(f"settings:{provider}")
    keys = setting_keys()
    for i in range(400 * RUNS):
        config = {
            rng.choice(keys): random_value(rng, keys) for _ in range(rng.randint(0, len(keys)))
        }
        if rng.random() < 0.7:
            config["base_url"] = rng.choice(["https://ats.example.com", random_url(rng)])
        try:
            once = validate(provider, config)
        except AdapterError:
            continue
        assert isinstance(once, dict), (SEED, provider, i)
        assert validate(provider, once) == once, (SEED, provider, i, config)
        json.dumps(once, allow_nan=False)  # stored as JSONB: no NaN, nothing unserialisable


# Candidate access: DPoP proofs (RFC 9449).

URL = "https://api.hirevion.localhost/api/v1/candidate-auth/login"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def public_jwk(key: ec.EllipticCurvePrivateKey) -> dict[str, str]:
    numbers = key.public_key().public_numbers()
    return {
        "kty": "EC",
        "crv": "P-256",
        "x": b64(numbers.x.to_bytes(32, "big")),
        "y": b64(numbers.y.to_bytes(32, "big")),
    }


def decoded(token: str) -> tuple[bytes, ...] | None:
    """The token's three parts as PyJWT reads them, or None if it can't be read."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        return tuple(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)) for p in parts)
    except (binascii.Error, ValueError):
        return None


TOKEN_CHARS = string.ascii_letters + string.digits + "-_.=+/! "


def mutate_token(rng: random.Random, token: str) -> str:
    chars = list(token)
    for _ in range(rng.randint(1, 4)):
        op = rng.randrange(4)
        if op == 0 and chars:
            chars[rng.randrange(len(chars))] = rng.choice(TOKEN_CHARS)
        elif op == 1:
            chars.insert(rng.randrange(len(chars) + 1), rng.choice(TOKEN_CHARS))
        elif op == 2 and chars:
            del chars[rng.randrange(len(chars))]
        else:
            parts = "".join(chars).split(".")
            rng.shuffle(parts)
            chars = list(".".join(parts))
    return "".join(chars)


@pytest.fixture(scope="module")
def key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


async def test_a_damaged_dpop_proof_is_refused(key: ec.EllipticCurvePrivateKey) -> None:
    rng = rng_for("dpop-mutated")
    now = time.time()
    good = jwt.encode(
        {"jti": "j-1", "htm": "POST", "htu": URL, "iat": int(now)},
        key,
        algorithm="ES256",
        headers={"typ": "dpop+jwt", "jwk": public_jwk(key)},
    )
    for i in range(500 * RUNS):
        token = mutate_token(rng, good)
        try:
            await check_proof(token, method="POST", url=URL, replay=MemoryReplayCache(), now=now)
        except DpopError:
            continue
        # Only a change base64 ignores (an unused trailing bit) may still verify.
        assert decoded(token) == decoded(good), (SEED, i, token)


async def test_a_signed_dpop_proof_of_any_shape_is_refused_unless_it_is_right(
    key: ec.EllipticCurvePrivateKey,
) -> None:
    rng = rng_for("dpop-claims")
    now = time.time()
    jwk = public_jwk(key)
    values: list[Any] = [
        None,
        True,
        0,
        -1,
        1e308,
        10**400,
        math.nan,
        math.inf,
        "",
        "POST",
        "post",
        URL,
        URL.upper(),
        "https://api.hirevion.localhost:abc/api/v1/candidate-auth/login",
        "https://[/x",
        [],
        {},
        "a" * 5000,
        int(now),
        now - 30,
        int(now) - 3600,
    ]
    headers: list[Any] = [
        {"typ": "dpop+jwt", "jwk": jwk},
        {"typ": "dpop+jwt", "jwk": jwk},
        {"typ": "JWT", "jwk": jwk},
        {"typ": "dpop+jwt"},
        {"typ": "dpop+jwt", "jwk": "x"},
        {"typ": "dpop+jwt", "jwk": [1]},
        {"typ": "dpop+jwt", "jwk": {**jwk, "d": "x"}},
        {"typ": "dpop+jwt", "jwk": {**jwk, "crv": "P-384"}},
        {"typ": "dpop+jwt", "jwk": {**jwk, "x": 5}},
    ]
    for i in range(600 * RUNS):
        names = rng.sample(["jti", "htm", "htu", "iat"], rng.randint(0, 4))
        claims = {name: rng.choice(values) for name in names}
        if rng.random() < 0.5:  # mostly right, one claim wrong: the checks after the signature
            claims = {"jti": "j", "htm": "POST", "htu": URL, "iat": int(now)}
            claims[rng.choice(list(claims))] = rng.choice(values)
        header = rng.choice(headers)
        token = jwt.encode(claims, key, algorithm="ES256", headers=header)
        try:
            await check_proof(token, method="POST", url=URL, replay=MemoryReplayCache(), now=now)
        except DpopError:
            continue
        iat = claims.get("iat")
        assert header == {"typ": "dpop+jwt", "jwk": jwk}, (SEED, i, header)
        assert claims.get("htm") == "POST" and claims.get("htu") in (URL, URL.upper()), claims
        assert isinstance(claims.get("jti"), str) and 0 < len(claims["jti"]) <= 64, claims
        assert isinstance(iat, int | float) and not isinstance(iat, bool), (SEED, i, claims)
        assert math.isfinite(iat) and abs(now - iat) <= 60, (SEED, i, claims)
