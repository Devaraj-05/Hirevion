"""SAML 2.0 as a service provider (D4-3, ADR-0100): the request, both metadata documents, and a
response's validation, including the signature-wrapping attacks (XSW) it refuses."""

import base64
import copy
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from lxml import etree
from signxml import DigestAlgorithm, SignatureMethod

from hirevion_core.identity import saml
from hirevion_core.identity.fake_saml_idp import (
    DS,
    EMAIL,
    MD,
    PERSISTENT,
    POST,
    REDIRECT,
    SAML,
    SAMLP,
    TRANSIENT,
    FakeSamlIdp,
    Request,
    decode,
    encode,
    key_and_certificate,
)

SP = "https://app.hirevion.localhost/api/v1/auth/sso/saml/metadata"
ACS = "https://app.hirevion.localhost/api/v1/auth/sso/saml/acs"
NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
IDP = FakeSamlIdp()
REQUEST = Request("_req0123456789abcdef", ACS, "relay", False, SP, IDP.sso_url)
ATTRIBUTES = {"email": ["asha@acme.example.test"], "groups": ["hirevion-admins", "staff"]}


def expected(**changes: object) -> saml.Expected:
    base = saml.Expected(
        sp_entity_id=SP,
        acs_url=ACS,
        request_id=REQUEST.id,
        idp_entity_id=IDP.entity_id,
        certificates=(IDP.certificate,),
        now=NOW,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def answer(sign: str = "assertion", **changes: object) -> str:
    return IDP.post(
        REQUEST,
        audience=SP,
        name_id="asha@acme.example.test",
        sign=sign,
        now=NOW,
        attributes=ATTRIBUTES,
        **changes,
    )


def refused(response: str, **changes: object) -> saml.SamlError:
    with pytest.raises(saml.SamlError) as error:
        saml.validate(response, expected(**changes))
    return error.value


# The request and the metadata


def test_the_request_goes_by_redirect_with_our_acs_and_its_id() -> None:
    xml = saml.authn_request(
        request_id="_abc",
        issued_at=NOW,
        destination=IDP.sso_url,
        acs_url=ACS,
        sp_entity_id=SP,
        force_authn=False,
    )
    url = saml.redirect_url(IDP.sso_url + "?tenant=acme", xml, "relay-state")
    read = IDP.read(url)
    assert (read.id, read.acs_url, read.relay_state, read.issuer) == (
        "_abc",
        ACS,
        "relay-state",
        SP,
    )
    assert read.destination == IDP.sso_url and read.force_authn is False
    assert "tenant=acme" in url  # the provider's own parameters are kept
    again = saml.authn_request(
        request_id="_def",
        issued_at=NOW,
        destination=IDP.sso_url,
        acs_url=ACS,
        sp_entity_id=SP,
        force_authn=True,
    )
    assert IDP.read(saml.redirect_url(IDP.sso_url, again, "r")).force_authn is True


def test_request_ids_are_long_random_and_never_start_with_a_digit() -> None:
    ids = {saml.new_request_id() for _ in range(50)}
    assert len(ids) == 50 and all(value[0] == "_" and len(value) >= 33 for value in ids)


def test_our_metadata_names_the_acs_and_asks_for_signed_assertions() -> None:
    root = etree.fromstring(saml.sp_metadata(entity_id=SP, acs_urls=[ACS, "http://x/acs"]))
    assert root.get("entityID") == SP
    descriptor = root.find(f"{{{MD}}}SPSSODescriptor")
    assert descriptor is not None and descriptor.get("WantAssertionsSigned") == "true"
    services = descriptor.findall(f"{{{MD}}}AssertionConsumerService")
    assert [(s.get("Binding"), s.get("Location")) for s in services] == [
        (POST, ACS),
        (POST, "http://x/acs"),
    ]


def test_the_providers_metadata_gives_its_entity_sign_in_url_and_certificate() -> None:
    found = saml.parse_metadata(IDP.metadata())
    assert found.entity_id == IDP.entity_id and found.sso_url == IDP.sso_url
    assert found.certificates == (saml.normalise_certificate(IDP.certificate),)


@pytest.mark.parametrize(
    ("metadata", "why"),
    [
        (IDP.metadata(bindings=(POST,)), "HTTP-Redirect"),
        ("<not-metadata/>", "EntityDescriptor"),
        (
            '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
            '<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata">&e;'
            "</md:EntityDescriptor>",
            "DOCTYPE",
        ),
    ],
)
def test_unusable_metadata_is_refused(metadata: str, why: str) -> None:
    with pytest.raises(saml.SamlError, match=why):
        saml.parse_metadata(metadata)


def test_metadata_may_still_list_the_certificate_the_provider_replaced() -> None:
    """After a key roll the old certificate can stay in the metadata past its last day. The ones
    in date are used; when none is, the metadata is refused, saying why."""
    _key, old = key_and_certificate("old", valid_from=NOW - timedelta(days=400), days=30)
    bare = "".join(line for line in old.splitlines() if not line.startswith("-----"))
    document = IDP.metadata()
    start = document.index("<md:KeyDescriptor")
    end = document.index("</md:KeyDescriptor>") + len("</md:KeyDescriptor>")
    current = document[start:end]
    body = current[current.index("X509Certificate>") + 16 : current.index("</ds:X509Certificate")]
    expired = current.replace(body, bare)
    found = saml.parse_metadata(document[:start] + expired + document[start:])
    assert found.certificates == (saml.normalise_certificate(IDP.certificate),)
    with pytest.raises(saml.SamlError, match="expired"):
        saml.parse_metadata(document[:start] + expired + document[end:])


def test_a_certificate_must_parse_and_be_in_date() -> None:
    assert saml.normalise_certificate(IDP.certificate).startswith("-----BEGIN CERTIFICATE-----")
    with pytest.raises(saml.SamlError, match="certificate"):
        saml.normalise_certificate("not a certificate")
    _key, old = key_and_certificate("old", valid_from=NOW - timedelta(days=400), days=30)
    with pytest.raises(saml.SamlError, match="expired"):
        saml.normalise_certificate(old, now=NOW)


# Accepted answers


@pytest.mark.parametrize("sign", ["assertion", "response", "both"])
def test_a_signed_answer_is_read_from_what_was_signed(sign: str) -> None:
    found = saml.validate(answer(sign), expected())
    assert found.name_id == "asha@acme.example.test" and found.name_id_format == EMAIL
    assert found.attributes["groups"] == ["hirevion-admins", "staff"]
    assert found.authn_instant == NOW and found.expires_at == NOW + timedelta(minutes=5)
    assert found.id.startswith("_a")


def test_a_second_certificate_lets_a_key_roll_over() -> None:
    _key, other = key_and_certificate("next")
    assert saml.validate(answer(), expected(certificates=(other, IDP.certificate))).name_id


def test_a_little_clock_skew_is_allowed() -> None:
    assert saml.validate(answer(), expected(now=NOW + timedelta(minutes=6))).name_id
    assert saml.validate(answer(), expected(now=NOW - timedelta(minutes=2))).name_id


def test_line_wrapped_base64_is_read() -> None:
    whole = answer()
    wrapped = "\r\n".join(whole[i : i + 76] for i in range(0, len(whole), 76))
    assert saml.validate(wrapped, expected()).name_id


# Signatures


def test_an_unsigned_answer_is_refused() -> None:
    assert "signed" in str(refused(answer("none")))


def test_a_signature_by_another_key_is_refused() -> None:
    key, certificate = key_and_certificate("intruder")
    assertion = IDP.assertion(REQUEST, audience=SP, name_id="asha@acme.example.test", now=NOW)
    signed = IDP.sign(assertion, key=key, certificate=certificate)
    refused(encode(IDP.response(REQUEST, signed, now=NOW)))


def test_tampering_after_signing_is_refused() -> None:
    root = decode(answer())
    root.find(f".//{{{SAML}}}NameID").text = "boss@acme.example.test"  # type: ignore[union-attr]
    refused(encode(root))


def test_sha1_signatures_are_refused() -> None:
    assert SignatureMethod.RSA_SHA1 not in saml.SIGNATURES.signature_methods
    assert DigestAlgorithm.SHA1 not in saml.SIGNATURES.digest_algorithms
    assert not any("HMAC" in method.name for method in saml.SIGNATURES.signature_methods)
    assertion = IDP.assertion(REQUEST, audience=SP, name_id="asha@acme.example.test", now=NOW)
    try:
        signed = IDP.sign(assertion, algorithm=SignatureMethod.RSA_SHA1)
    except Exception:
        pytest.skip("the signer refuses SHA-1")
    refused(encode(IDP.response(REQUEST, signed, now=NOW)))


def _forged(name_id: str = "boss@acme.example.test") -> etree._Element:
    return IDP.assertion(REQUEST, audience=SP, name_id=name_id, now=NOW)


def xsw_extensions_hold_the_original() -> etree._Element:
    """XSW1/XSW2: the signed original moved into Extensions; a forged assertion with the
    original's signature (and so its ID's reference) where the reader looks."""
    root = decode(answer())
    original = root.find(f"{{{SAML}}}Assertion")
    assert original is not None
    forged = _forged()
    forged.set("ID", original.get("ID", ""))
    forged.find(f"{{{SAML}}}Issuer").addnext(  # type: ignore[union-attr]
        copy.deepcopy(original.find(f"{{{DS}}}Signature"))
    )
    extensions = etree.Element(f"{{{SAMLP}}}Extensions")
    extensions.append(copy.deepcopy(original))
    root.replace(original, forged)
    root.find(f"{{{SAMLP}}}Status").addprevious(extensions)  # type: ignore[union-attr]
    return root


def xsw_new_id_points_at_the_moved_original() -> etree._Element:
    """XSW3/XSW4: the forged assertion has its own ID; its copied signature still points at the
    original, moved elsewhere in the document."""
    root = decode(answer())
    original = root.find(f"{{{SAML}}}Assertion")
    assert original is not None
    forged = _forged()
    forged.find(f"{{{SAML}}}Issuer").addnext(  # type: ignore[union-attr]
        copy.deepcopy(original.find(f"{{{DS}}}Signature"))
    )
    root.replace(original, forged)
    forged.append(copy.deepcopy(original))  # inside the forged one, as XSW4 does
    return root


def xsw_original_inside_advice() -> etree._Element:
    """XSW5/XSW6: an unsigned forged assertion carrying the signed original in its Advice."""
    root = decode(answer())
    original = root.find(f"{{{SAML}}}Assertion")
    assert original is not None
    forged = _forged()
    advice = etree.SubElement(forged, f"{{{SAML}}}Advice")
    advice.append(copy.deepcopy(original))
    root.replace(original, forged)
    return root


def xsw_second_assertion() -> etree._Element:
    """XSW7: the signed original and a forged second assertion side by side."""
    root = decode(answer())
    root.append(_forged())
    return root


def xsw_signed_response_wrapped() -> etree._Element:
    """XSW8 on a signed response: a forged response whose signature points at the signed
    original, kept inside it."""
    original = decode(answer("response"))
    forged = IDP.response(REQUEST, _forged(), now=NOW)
    signature = original.find(f"{{{DS}}}Signature")
    assert signature is not None
    forged.find(f"{{{SAML}}}Issuer").addnext(copy.deepcopy(signature))  # type: ignore[union-attr]
    extensions = etree.Element(f"{{{SAMLP}}}Extensions")
    extensions.append(copy.deepcopy(original))
    forged.find(f"{{{SAMLP}}}Status").addprevious(extensions)  # type: ignore[union-attr]
    return forged


def xsw_signature_over_another_element() -> etree._Element:
    """A valid signature of something else (the subject) placed in the assertion."""
    root = decode(answer("none"))
    assertion = root.find(f"{{{SAML}}}Assertion")
    assert assertion is not None
    subject = assertion.find(f"{{{SAML}}}Subject")
    assert subject is not None
    subject.set("ID", "_subject")
    signed_subject = IDP.sign(copy.deepcopy(subject))
    assertion.find(f"{{{SAML}}}Issuer").addnext(  # type: ignore[union-attr]
        copy.deepcopy(signed_subject.find(f"{{{DS}}}Signature"))
    )
    return root


@pytest.mark.parametrize(
    "attack",
    [
        xsw_extensions_hold_the_original,
        xsw_new_id_points_at_the_moved_original,
        xsw_original_inside_advice,
        xsw_second_assertion,
        xsw_signed_response_wrapped,
        xsw_signature_over_another_element,
    ],
)
def test_signature_wrapping_is_refused(attack) -> None:
    refused(encode(attack()))


def test_a_comment_cannot_shorten_the_name_id() -> None:
    """Some readers stop at a comment, taking `admin@acme.example.test<!---->.evil.test` for
    the administrator. This one reads the whole signed value."""
    assertion = IDP.assertion(
        REQUEST, audience=SP, name_id="admin@acme.example.test.evil.test", now=NOW
    )
    signed = IDP.sign(assertion)
    name = signed.find(f".//{{{SAML}}}NameID")
    assert name is not None
    name.text = "admin@acme.example.test"
    comment = etree.Comment("")
    comment.tail = ".evil.test"
    name.append(comment)
    found = saml.validate(encode(IDP.response(REQUEST, signed, now=NOW)), expected())
    assert found.name_id == "admin@acme.example.test.evil.test"


def test_doctype_and_entities_are_refused() -> None:
    xml = etree.tostring(decode(answer())).decode("utf-8")
    poisoned = '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x "boss@acme.example.test">]>' + xml
    assert "DOCTYPE" in str(refused(base64.b64encode(poisoned.encode()).decode("ascii")))


def test_an_encrypted_assertion_is_refused() -> None:
    root = decode(answer())
    assertion = root.find(f"{{{SAML}}}Assertion")
    assert assertion is not None
    encrypted = etree.Element(f"{{{SAML}}}EncryptedAssertion")
    root.replace(assertion, encrypted)
    assert "encrypted" in str(refused(encode(root)))


@pytest.mark.parametrize("value", ["not base64!", base64.b64encode(b"<x").decode()])
def test_garbage_is_refused(value: str) -> None:
    refused(value)


def test_an_oversized_answer_is_refused() -> None:
    refused(base64.b64encode(b" " * (saml.MAX_RESPONSE_BYTES + 1)).decode("ascii"))


# What the signed answer must say


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"audience": "https://other.example.test"}, "audience"),
        ({"recipient": "https://evil.example.test/acs"}, "recipient"),
        ({"in_response_to": "_another"}, "request"),
        ({"issuer": "https://evil.example.test/saml"}, "issuer"),
        ({"name_id_format": TRANSIENT}, "transient"),
        ({"audience_restriction": False}, "audience"),
        ({"bearer": False}, "bearer"),
        ({"destination": "https://evil.example.test/acs"}, "destination"),
        ({"in_response_to_response": "_another"}, "request"),
    ],
)
def test_what_the_assertion_says_is_checked(changes: dict[str, object], why: str) -> None:
    response = IDP.post(
        REQUEST,
        audience=str(changes.pop("audience", SP)),
        name_id="asha@acme.example.test",
        now=NOW,
        **changes,
    )
    assert why in str(refused(response)).lower()


def test_an_expired_or_early_answer_is_refused() -> None:
    assert "expired" in str(refused(answer(), now=NOW + timedelta(minutes=10)))
    assert "not yet" in str(refused(answer(), now=NOW - timedelta(minutes=5)))


def test_a_refusal_at_the_provider_says_so() -> None:
    error = refused(
        answer(
            status="urn:oasis:names:tc:SAML:2.0:status:Responder",
            second_status="urn:oasis:names:tc:SAML:2.0:status:RequestDenied",
        )
    )
    assert error.reason == "cancelled"
    assert refused(answer(status="urn:oasis:names:tc:SAML:2.0:status:Requester")).reason == "failed"
    # The provider's own signature on it, and a refusal of somebody else's request.
    denied = {
        "status": "urn:oasis:names:tc:SAML:2.0:status:Responder",
        "second_status": "urn:oasis:names:tc:SAML:2.0:status:RequestDenied",
    }
    assert refused(answer(sign="response", **denied)).reason == "cancelled"
    other = refused(answer(in_response_to_response="_another", **denied))
    assert "another request" in str(other) and other.reason == "failed"


def test_a_step_up_needs_a_fresh_sign_in() -> None:
    earlier = answer(authn_instant=NOW - timedelta(hours=2))
    assert "again" in str(refused(earlier, authn_after=NOW - timedelta(minutes=1)))
    fresh = answer(authn_instant=NOW)
    assert saml.validate(fresh, expected(authn_after=NOW - timedelta(minutes=1))).name_id


def test_a_persistent_name_id_is_a_subject_and_attributes_give_the_email() -> None:
    response = IDP.post(
        REQUEST,
        audience=SP,
        name_id="5b4f1e7a-3c2d",
        name_id_format=PERSISTENT,
        now=NOW,
        attributes=ATTRIBUTES,
    )
    found = saml.validate(response, expected())
    assert (found.name_id, found.name_id_format) == ("5b4f1e7a-3c2d", PERSISTENT)
    assert found.attributes["email"] == ["asha@acme.example.test"]


def test_attribute_values_and_names_are_read_whole() -> None:
    assert saml.EMAIL_ATTRIBUTES[0] == "email"  # then mail, then Entra's claim URI
    response = IDP.post(
        REQUEST,
        audience=SP,
        name_id="asha@acme.example.test",
        now=NOW,
        attributes={"displayName": ["Asha  Rao"], "groups": []},
    )
    found = saml.validate(response, expected())
    assert found.attributes["displayName"] == ["Asha  Rao"]
    assert found.attributes["groups"] == []


def test_redirect_binding_is_named() -> None:
    assert saml.REDIRECT_BINDING == REDIRECT
