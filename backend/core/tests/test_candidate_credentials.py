"""A candidate's sign-in, sent in their invitation (C8-34, ADR-0091): a password made for each
candidate, and the seal that keeps it unreadable until the email is sent."""

import base64
import os
import re

import pytest
from pydantic import SecretStr

from hirevion_core.access.errors import Unavailable
from hirevion_core.candidate_access.accounts import new_password
from hirevion_core.mail.sealing import seal, unseal
from hirevion_core.mail.settings import MailSettings

SHAPE = re.compile(r"[A-HJ-NP-Za-km-z2-9]{4}(-[A-HJ-NP-Za-km-z2-9]{4}){3}")
KEYED = MailSettings(mail_key=SecretStr(base64.b64encode(os.urandom(32)).decode()))


def test_each_candidate_gets_a_different_password_easy_to_type() -> None:
    passwords = {new_password() for _ in range(200)}
    assert len(passwords) == 200
    for password in passwords:
        # Four groups of four, without look-alikes (0, O, 1, l, I).
        assert SHAPE.fullmatch(password), password


def test_a_sealed_value_opens_only_for_its_recipient() -> None:
    sealed = seal(KEYED, "Asha.Rao@example.test", "Xk7p-Rm4q-Tw9z-Hn3c")
    assert sealed.startswith("sealed:v1:")
    assert "Xk7p" not in sealed
    assert unseal(KEYED, "asha.rao@example.test", sealed) == "Xk7p-Rm4q-Tw9z-Hn3c"
    with pytest.raises(Unavailable):
        unseal(KEYED, "ravi@example.test", sealed)
    other = MailSettings(mail_key=SecretStr(base64.b64encode(os.urandom(32)).decode()))
    with pytest.raises(Unavailable):
        unseal(other, "asha.rao@example.test", sealed)


def test_sealing_needs_the_mail_key() -> None:
    with pytest.raises(Unavailable) as refused:
        seal(MailSettings(mail_key=SecretStr("")), "asha@example.test", "secret")
    assert refused.value.code == "mail-key-missing"
