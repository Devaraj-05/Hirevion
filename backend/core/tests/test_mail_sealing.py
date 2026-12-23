"""What lets an email's reader in, a link or a code, is unreadable until the email is sent
(ADR-0091, ADR-0123)."""

import base64
import os

import pytest
from pydantic import SecretStr

from hirevion_core.access.errors import Unavailable
from hirevion_core.mail.sealing import opened_context, seal, sealed_context, unseal
from hirevion_core.mail.settings import MailSettings

KEYED = MailSettings(mail_key=SecretStr(base64.b64encode(os.urandom(32)).decode()))


def test_a_sealed_value_opens_only_for_its_recipient() -> None:
    sealed = seal(KEYED, "Asha.Rao@example.test", "one-time-value")
    assert sealed.startswith("sealed:v1:")
    assert "one-time" not in sealed
    assert unseal(KEYED, "asha.rao@example.test", sealed) == "one-time-value"
    with pytest.raises(Unavailable):
        unseal(KEYED, "ravi@example.test", sealed)
    other = MailSettings(mail_key=SecretStr(base64.b64encode(os.urandom(32)).decode()))
    with pytest.raises(Unavailable):
        unseal(other, "asha.rao@example.test", sealed)


def test_sealing_needs_the_mail_key() -> None:
    with pytest.raises(Unavailable) as refused:
        seal(MailSettings(mail_key=SecretStr("")), "asha@example.test", "secret")
    assert refused.value.code == "mail-key-missing"


def test_links_and_codes_are_always_sealed_and_nothing_else() -> None:
    context = {
        "name": "Asha",
        "link": "https://candidate.example.test/reset-password/abc",
        "account_link": "https://candidate.example.test/invitation/abc",
        "code": "123456",
        "notices_link": "https://candidate.example.test/notices",
        "reason": "",
    }
    stored, names = sealed_context(KEYED, "asha@example.test", context)
    assert sorted(names) == ["account_link", "code", "link"]
    assert {name: stored[name] for name in ("name", "notices_link", "reason")} == {
        name: context[name] for name in ("name", "notices_link", "reason")
    }
    assert "abc" not in str([stored[name] for name in names]) and "123456" not in str(stored)
    payload = {"to": "asha@example.test", "context": stored, "sealed": names}
    assert opened_context(KEYED, payload) == context
    # An email queued before links were sealed is read as it is.
    assert opened_context(KEYED, {"to": "asha@example.test", "context": context}) == context
