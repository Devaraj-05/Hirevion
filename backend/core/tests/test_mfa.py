"""TOTP two-step sign-in (D4-1 SP-19, ADR-0086): RFC 6238 codes, sealed secrets, recovery
codes and who must use it."""

import base64
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import SecretStr

from hirevion_core.access.errors import Unavailable
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.mfa import (
    hash_recovery_code,
    mfa_policy,
    mfa_required,
    new_recovery_codes,
    normalise_recovery_code,
    open_secret,
    seal_secret,
)
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.totp import (
    code_at,
    encode_secret,
    generate_secret,
    provisioning_uri,
    qr_svg,
    step_at,
    verify,
)

RFC_SECRET = b"12345678901234567890"


def at(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


@pytest.mark.parametrize(
    ("seconds", "code"),
    [
        (59, "94287082"),
        (1111111109, "07081804"),
        (1111111111, "14050471"),
        (1234567890, "89005924"),
        (2000000000, "69279037"),
        (20000000000, "65353130"),
    ],
)
def test_codes_match_the_rfc_6238_vectors(seconds: int, code: str) -> None:
    assert code_at(RFC_SECRET, step_at(at(seconds)), digits=8) == code


def test_a_code_is_accepted_one_step_either_side_and_never_twice() -> None:
    now = at(1_800_000_000)
    step = step_at(now)
    secret = generate_secret()
    assert len(secret) == 20
    for drift in (-1, 0, 1):
        assert (
            verify(secret, code_at(secret, step + drift), now=now, last_step=None) == step + drift
        )
    assert verify(secret, code_at(secret, step + 2), now=now, last_step=None) is None
    assert verify(secret, code_at(secret, step - 2), now=now, last_step=None) is None
    # The step a code was used in, and any before it, can't be used again.
    assert verify(secret, code_at(secret, step), now=now, last_step=step) is None
    assert verify(secret, code_at(secret, step + 1), now=now, last_step=step) == step + 1


def test_a_code_may_carry_spaces_but_nothing_else() -> None:
    now = at(1_800_000_000)
    secret = generate_secret()
    code = code_at(secret, step_at(now))
    assert verify(secret, f"{code[:3]} {code[3:]}", now=now, last_step=None) == step_at(now)
    assert verify(secret, "", now=now, last_step=None) is None
    assert verify(secret, "12345", now=now, last_step=None) is None
    assert verify(secret, "abcdef", now=now, last_step=None) is None


def test_the_provisioning_uri_and_its_qr_code() -> None:
    secret = bytes(range(20))
    uri = provisioning_uri(secret, account="asha@acme.example.test", issuer="Hirevion")
    assert uri == (
        "otpauth://totp/Hirevion:asha%40acme.example.test"
        f"?secret={encode_secret(secret)}&issuer=Hirevion&algorithm=SHA1&digits=6&period=30"
    )
    assert "=" not in encode_secret(secret)
    svg = qr_svg(uri)
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    assert "<script" not in svg


def settings_with_key() -> IdentitySettings:
    return IdentitySettings(mfa_key=SecretStr(base64.b64encode(os.urandom(32)).decode()))


def test_a_sealed_secret_opens_only_for_its_user() -> None:
    settings = settings_with_key()
    user, other = uuid4(), uuid4()
    secret = generate_secret()
    sealed = seal_secret(settings, user, secret)
    assert secret not in sealed
    assert open_secret(settings, user, sealed) == secret
    with pytest.raises(Unavailable) as refused:
        open_secret(settings, other, sealed)
    assert refused.value.code == "mfa-secret-unreadable"


def test_without_a_key_nothing_is_sealed() -> None:
    with pytest.raises(Unavailable) as refused:
        seal_secret(IdentitySettings(mfa_key=SecretStr("")), uuid4(), generate_secret())
    assert refused.value.code == "mfa-key-missing"


def test_recovery_codes_are_ten_distinct_codes_that_normalise() -> None:
    codes = new_recovery_codes()
    assert len(codes) == 10 and len(set(codes)) == 10
    for code in codes:
        assert len(code) == 11 and code[5] == "-"
        assert normalise_recovery_code(code.upper().replace("-", " ")) == code.replace("-", "")
        assert hash_recovery_code(code) == hash_recovery_code(code.upper())
    assert normalise_recovery_code("too-short") is None
    assert normalise_recovery_code("") is None
    assert normalise_recovery_code("0o1il-0o1il") is None


def test_who_must_use_two_step_sign_in() -> None:
    organization = uuid4()
    # The Platform's super admins always.
    assert mfa_required(
        organization_id=PLATFORM_ORGANIZATION_ID, role_keys=set(), policy="optional"
    )
    # An organisation's admins by default, and everyone when it says so.
    assert mfa_required(organization_id=organization, role_keys={"org_admin"}, policy="admins")
    assert not mfa_required(organization_id=organization, role_keys={"recruiter"}, policy="admins")
    assert mfa_required(organization_id=organization, role_keys={"recruiter"}, policy="everyone")
    assert not mfa_required(
        organization_id=organization, role_keys={"org_admin"}, policy="optional"
    )


def test_the_policy_defaults_to_admins() -> None:
    assert mfa_policy({}) == "admins"
    assert mfa_policy({"mfa": "everyone"}) == "everyone"
    assert mfa_policy({"mfa": "optional"}) == "optional"
    assert mfa_policy({"mfa": "nonsense"}) == "admins"
