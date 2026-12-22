"""SAML 2.0 as a service provider (D4-3 SP-19, ADR-0100): the AuthnRequest, our metadata and the
provider's, and the checks a Response must pass before anyone is signed in.

The answer's signature is checked against the certificates the organisation configured, never
against a key the message brings, and then only what was signed is read ("see what is signed"):
each signed element is verified on a copy of its own, its signature a direct child of it, and the
element signxml says was signed must be that element. Exactly one assertion, no duplicate IDs, no
DOCTYPE, no comments (a comment could otherwise cut a NameID short), and SHA-2 or stronger. That
refuses the signature-wrapping family (XSW1 to XSW8): a forged copy, a moved original, a second
assertion, or a signature over something else.

Only answers to our own requests are accepted (no IdP-initiated sign-in): the request's ID, our
ACS URL and our entity ID must all come back in the signed assertion.
"""

from __future__ import annotations

import base64
import binascii
import secrets
import zlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from lxml import etree
from signxml.algorithms import DigestAlgorithm, SignatureMethod
from signxml.exceptions import SignXMLException
from signxml.verifier import SignatureConfiguration, XMLVerifier

SAMLP = "urn:oasis:names:tc:SAML:2.0:protocol"
SAML = "urn:oasis:names:tc:SAML:2.0:assertion"
MD = "urn:oasis:names:tc:SAML:2.0:metadata"
DS = "http://www.w3.org/2000/09/xmldsig#"
XENC = "http://www.w3.org/2001/04/xmlenc#"
REDIRECT_BINDING = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect"
POST_BINDING = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"
SUCCESS = "urn:oasis:names:tc:SAML:2.0:status:Success"
BEARER = "urn:oasis:names:tc:SAML:2.0:cm:bearer"
EMAIL_FORMAT = "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"
PERSISTENT_FORMAT = "urn:oasis:names:tc:SAML:2.0:nameid-format:persistent"
UNSPECIFIED_FORMAT = "urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified"
TRANSIENT_FORMAT = "urn:oasis:names:tc:SAML:2.0:nameid-format:transient"
# Where the email is, when the NameID isn't one: the plain names, then Entra ID's claim URI.
EMAIL_ATTRIBUTES = (
    "email",
    "mail",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress",
)
NAME_ATTRIBUTES = (
    "displayName",
    "name",
    "http://schemas.microsoft.com/identity/claims/displayname",
)
GIVEN_NAME_ATTRIBUTES = (
    "givenName",
    "firstName",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/givenname",
)
FAMILY_NAME_ATTRIBUTES = (
    "surname",
    "lastName",
    "sn",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/surname",
)
MAX_RESPONSE_BYTES = 256 * 1024
MAX_METADATA_BYTES = 512 * 1024
MAX_CERTIFICATES = 3
SKEW = timedelta(minutes=2)
_DENIED = frozenset(
    {
        "urn:oasis:names:tc:SAML:2.0:status:RequestDenied",
        "urn:oasis:names:tc:SAML:2.0:status:AuthnFailed",
        "urn:oasis:names:tc:SAML:2.0:status:NoPassive",
    }
)
SIGNATURES = SignatureConfiguration(
    location="./",
    expect_references=1,
    signature_methods=frozenset(
        {
            SignatureMethod.RSA_SHA256,
            SignatureMethod.RSA_SHA384,
            SignatureMethod.RSA_SHA512,
            SignatureMethod.ECDSA_SHA256,
            SignatureMethod.ECDSA_SHA384,
            SignatureMethod.ECDSA_SHA512,
        }
    ),
    digest_algorithms=frozenset(
        {DigestAlgorithm.SHA256, DigestAlgorithm.SHA384, DigestAlgorithm.SHA512}
    ),
)


class SamlError(Exception):
    """Why an answer or a metadata document can't be used. `reason` is what the sign-in page
    says: the person turned the provider down (`cancelled`) or anything else (`failed`)."""

    def __init__(self, why: str, reason: Literal["failed", "cancelled"] = "failed") -> None:
        super().__init__(why)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class IdpMetadata:
    entity_id: str
    sso_url: str
    certificates: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Expected:
    """What an answer must be about: our request, our ACS, our entity ID, from the provider
    the organisation configured."""

    sp_entity_id: str
    acs_url: str
    request_id: str
    idp_entity_id: str
    certificates: tuple[str, ...]
    now: datetime
    authn_after: datetime | None = None
    """For a step-up: the provider must have signed the person in after this."""


@dataclass(frozen=True, slots=True)
class Assertion:
    """What a verified answer says, read from what was signed."""

    id: str
    name_id: str
    name_id_format: str
    authn_instant: datetime
    expires_at: datetime
    attributes: dict[str, list[str]] = field(default_factory=dict)


# Parsing


def _parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        remove_comments=True,
        remove_pis=True,
        huge_tree=False,
    )


def _parse(data: bytes, limit: int) -> etree._Element:
    if len(data) > limit:
        raise SamlError("the document is too large")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise SamlError("a DOCTYPE isn't allowed")
    try:
        root = etree.fromstring(data, parser=_parser())
    except etree.XMLSyntaxError as error:
        raise SamlError("the document isn't well-formed XML") from error
    if root.getroottree().docinfo.doctype:
        raise SamlError("a DOCTYPE isn't allowed")
    return root


def _text(element: etree._Element | None) -> str:
    return "".join(element.itertext()).strip() if element is not None else ""


def _instant(value: str | None, what: str) -> datetime:
    if not value:
        raise SamlError(f"the {what} has no time")
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError as error:
        raise SamlError(f"the {what}'s time can't be read") from error
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


# Certificates and metadata


def normalise_certificate(value: str, *, now: datetime | None = None) -> str:
    """A signing certificate as PEM, from PEM or the bare base64 metadata carries. Refuses one
    that doesn't parse or is out of date."""
    body = "".join(
        line.strip()
        for line in value.strip().splitlines()
        if line.strip() and not line.startswith("-----")
    )
    try:
        der = base64.b64decode(body, validate=True)
        certificate = x509.load_der_x509_certificate(der)
    except (ValueError, binascii.Error) as error:
        raise SamlError("the signing certificate can't be read") from error
    moment = now or datetime.now(UTC)
    if certificate.not_valid_after_utc <= moment:
        raise SamlError("the signing certificate has expired")
    if certificate.not_valid_before_utc > moment + SKEW:
        raise SamlError("the signing certificate isn't valid yet")
    return certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")


def parse_metadata(document: str | bytes, *, now: datetime | None = None) -> IdpMetadata:
    """The provider's entity ID, its HTTP-Redirect sign-in URL and its signing certificates."""
    data = document.encode("utf-8") if isinstance(document, str) else document
    root = _parse(data, MAX_METADATA_BYTES)
    if root.tag == f"{{{MD}}}EntitiesDescriptor":
        entities = [
            entity
            for entity in root.iter(f"{{{MD}}}EntityDescriptor")
            if entity.find(f"{{{MD}}}IDPSSODescriptor") is not None
        ]
        if len(entities) != 1:
            raise SamlError("the metadata must describe exactly one identity provider")
        root = entities[0]
    if root.tag != f"{{{MD}}}EntityDescriptor":
        raise SamlError("the metadata has no EntityDescriptor")
    entity_id = (root.get("entityID") or "").strip()
    descriptor = root.find(f"{{{MD}}}IDPSSODescriptor")
    if not entity_id or descriptor is None:
        raise SamlError("the metadata describes no identity provider")
    if SAMLP not in (descriptor.get("protocolSupportEnumeration") or ""):
        raise SamlError("the provider doesn't support SAML 2.0")
    services = [
        service.get("Location", "").strip()
        for service in descriptor.findall(f"{{{MD}}}SingleSignOnService")
        if service.get("Binding") == REDIRECT_BINDING
    ]
    if not services or not services[0]:
        raise SamlError("the provider offers no HTTP-Redirect sign-in")
    certificates: list[str] = []
    unusable: SamlError | None = None
    for key in descriptor.findall(f"{{{MD}}}KeyDescriptor"):
        if key.get("use") not in (None, "signing"):
            continue
        for value in key.iter(f"{{{DS}}}X509Certificate"):
            try:
                pem = normalise_certificate(_text(value), now=now)
            except SamlError as error:
                # A provider may go on listing the certificate it replaced: the ones in date do.
                unusable = unusable or error
                continue
            if pem not in certificates:
                certificates.append(pem)
    if not certificates:
        raise unusable or SamlError("the metadata has no signing certificate")
    return IdpMetadata(entity_id, services[0], tuple(certificates[:MAX_CERTIFICATES]))


# The request


def new_request_id() -> str:
    """An xs:ID (never starting with a digit) nobody can guess."""
    return f"_{secrets.token_hex(16)}"


def _instant_text(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def authn_request(
    *,
    request_id: str,
    issued_at: datetime,
    destination: str,
    acs_url: str,
    sp_entity_id: str,
    force_authn: bool,
) -> bytes:
    root = etree.Element(f"{{{SAMLP}}}AuthnRequest", nsmap={"samlp": SAMLP, "saml": SAML})
    root.set("ID", request_id)
    root.set("Version", "2.0")
    root.set("IssueInstant", _instant_text(issued_at))
    root.set("Destination", destination)
    root.set("AssertionConsumerServiceURL", acs_url)
    root.set("ProtocolBinding", POST_BINDING)
    if force_authn:
        root.set("ForceAuthn", "true")
    etree.SubElement(root, f"{{{SAML}}}Issuer").text = sp_entity_id
    policy = etree.SubElement(root, f"{{{SAMLP}}}NameIDPolicy")
    policy.set("Format", UNSPECIFIED_FORMAT)
    policy.set("AllowCreate", "true")
    return bytes(etree.tostring(root))


def redirect_url(sso_url: str, request: bytes, relay_state: str) -> str:
    """The HTTP-Redirect binding: the request deflated, base64'd, with the relay state."""
    compressor = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
    packed = compressor.compress(request) + compressor.flush()
    parts = urlsplit(sso_url)
    query = [
        *parse_qsl(parts.query, keep_blank_values=True),
        ("SAMLRequest", base64.b64encode(packed).decode("ascii")),
        ("RelayState", relay_state),
    ]
    return urlunsplit(parts._replace(query=urlencode(query)))


# Our metadata


def sp_metadata(*, entity_id: str, acs_urls: Sequence[str]) -> bytes:
    root = etree.Element(f"{{{MD}}}EntityDescriptor", nsmap={"md": MD})
    root.set("entityID", entity_id)
    descriptor = etree.SubElement(root, f"{{{MD}}}SPSSODescriptor")
    descriptor.set("AuthnRequestsSigned", "false")
    descriptor.set("WantAssertionsSigned", "true")
    descriptor.set("protocolSupportEnumeration", SAMLP)
    for name_format in (EMAIL_FORMAT, PERSISTENT_FORMAT):
        etree.SubElement(descriptor, f"{{{MD}}}NameIDFormat").text = name_format
    for index, url in enumerate(acs_urls):
        service = etree.SubElement(descriptor, f"{{{MD}}}AssertionConsumerService")
        service.set("Binding", POST_BINDING)
        service.set("Location", url)
        service.set("index", str(index))
        if index == 0:
            service.set("isDefault", "true")
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8"))


# The response


def _decode(value: str) -> bytes:
    compact = "".join(value.split())
    if len(compact) > (MAX_RESPONSE_BYTES * 4) // 3 + 4:
        raise SamlError("the answer is too large")
    try:
        return base64.b64decode(compact, validate=True)
    except (ValueError, binascii.Error) as error:
        raise SamlError("the answer isn't base64") from error


def _verified(element: etree._Element, certificates: Sequence[str]) -> etree._Element:
    """`element` as signed by one of `certificates`, read from what was signed. Verified on a
    copy of its own, so a reference can only reach inside it, and the signed element must be
    the element itself."""
    identifier = element.get("ID")
    if not identifier:
        raise SamlError("a signed element has no ID")
    data = etree.tostring(element)
    for certificate in certificates:
        try:
            result = XMLVerifier().verify(
                data,
                x509_cert=certificate,
                expect_config=SIGNATURES,
                id_attribute="ID",
            )
        except (SignXMLException, InvalidSignature, ValueError, etree.LxmlError):
            continue  # not this certificate's signature (or none at all): fail closed
        signed = result.signed_xml if not isinstance(result, list) else None
        if (
            not isinstance(signed, etree._Element)
            or signed.tag != element.tag
            or signed.get("ID") != identifier
        ):
            raise SamlError("the signature doesn't cover the element it is in")
        return signed
    raise SamlError("the signature isn't valid for the provider's certificates")


def _signature(element: etree._Element) -> bool:
    return element.find(f"{{{DS}}}Signature") is not None


def _no_duplicate_ids(root: etree._Element) -> None:
    seen: set[str] = set()
    for element in root.iter():
        identifier = element.get("ID") if isinstance(element.tag, str) else None
        if identifier is None:
            continue
        if identifier in seen:
            raise SamlError("an ID appears twice")
        seen.add(identifier)


def _status(response: etree._Element) -> None:
    code = response.find(f"{{{SAMLP}}}Status/{{{SAMLP}}}StatusCode")
    value = code.get("Value") if code is not None else None
    if value == SUCCESS:
        return
    nested = {
        item.get("Value")
        for item in (code.iter(f"{{{SAMLP}}}StatusCode") if code is not None else [])
    }
    reason: Literal["failed", "cancelled"] = "cancelled" if nested & _DENIED else "failed"
    raise SamlError(f"the provider answered {str(value)[-40:]}", reason)


def _check_response(response: etree._Element, expected: Expected) -> None:
    if response.tag != f"{{{SAMLP}}}Response" or response.get("Version") != "2.0":
        raise SamlError("the answer isn't a SAML 2.0 Response")
    destination = response.get("Destination")
    if destination is not None and destination != expected.acs_url:
        raise SamlError("the answer's destination is another address")
    in_response_to = response.get("InResponseTo")
    if in_response_to != expected.request_id:
        raise SamlError("the answer is to another request, or to none")
    issuer = response.find(f"{{{SAML}}}Issuer")
    if issuer is not None and _text(issuer) != expected.idp_entity_id:
        raise SamlError("the answer's issuer is another provider")
    _status(response)


def _check_assertion(assertion: etree._Element, expected: Expected) -> Assertion:
    now = expected.now
    if assertion.get("Version") != "2.0":
        raise SamlError("the assertion isn't SAML 2.0")
    if _text(assertion.find(f"{{{SAML}}}Issuer")) != expected.idp_entity_id:
        raise SamlError("the assertion's issuer is another provider")
    ends: list[datetime] = []
    conditions = assertion.find(f"{{{SAML}}}Conditions")
    if conditions is None:
        raise SamlError("the assertion has no conditions, so no audience")
    if (
        conditions.get("NotBefore")
        and _instant(conditions.get("NotBefore"), "condition") > now + SKEW
    ):
        raise SamlError("the assertion is not yet valid")
    if conditions.get("NotOnOrAfter"):
        end = _instant(conditions.get("NotOnOrAfter"), "condition")
        if end <= now - SKEW:
            raise SamlError("the assertion has expired")
        ends.append(end)
    restrictions = conditions.findall(f"{{{SAML}}}AudienceRestriction")
    if not restrictions:
        raise SamlError("the assertion names no audience")
    for restriction in restrictions:
        audiences = {_text(item) for item in restriction.findall(f"{{{SAML}}}Audience")}
        if expected.sp_entity_id not in audiences:
            raise SamlError("the assertion's audience is another service")
    subject = assertion.find(f"{{{SAML}}}Subject")
    name = subject.find(f"{{{SAML}}}NameID") if subject is not None else None
    if subject is None or name is None:
        raise SamlError("the assertion has no NameID")
    name_format = name.get("Format") or UNSPECIFIED_FORMAT
    if name_format == TRANSIENT_FORMAT:
        raise SamlError("a transient NameID can't identify a person twice")
    name_id = _text(name)
    if not name_id or len(name_id) > 255:
        raise SamlError("the NameID is empty or too long")
    confirmed: datetime | None = None
    for confirmation in subject.findall(f"{{{SAML}}}SubjectConfirmation"):
        if confirmation.get("Method") != BEARER:
            continue
        data = confirmation.find(f"{{{SAML}}}SubjectConfirmationData")
        if data is None:
            continue
        if data.get("Recipient") != expected.acs_url:
            raise SamlError("the assertion's recipient is another address")
        if data.get("InResponseTo") != expected.request_id:
            raise SamlError("the assertion answers another request")
        if data.get("NotBefore") and _instant(data.get("NotBefore"), "confirmation") > now + SKEW:
            raise SamlError("the confirmation is not yet valid")
        end = _instant(data.get("NotOnOrAfter"), "confirmation")
        if end <= now - SKEW:
            raise SamlError("the assertion has expired")
        confirmed = end
        break
    if confirmed is None:
        raise SamlError("the assertion has no bearer confirmation")
    ends.append(confirmed)
    statement = assertion.find(f"{{{SAML}}}AuthnStatement")
    if statement is None:
        raise SamlError("the assertion says nothing about signing in")
    authn_instant = _instant(statement.get("AuthnInstant"), "sign-in")
    if statement.get("SessionNotOnOrAfter"):
        session_end = _instant(statement.get("SessionNotOnOrAfter"), "session")
        if session_end <= now - SKEW:
            raise SamlError("the provider's session has expired")
    if expected.authn_after is not None and authn_instant < expected.authn_after - SKEW:
        raise SamlError("the provider didn't ask you to sign in again")
    attributes: dict[str, list[str]] = {}
    for statement_element in assertion.findall(f"{{{SAML}}}AttributeStatement"):
        for attribute in statement_element.findall(f"{{{SAML}}}Attribute"):
            attribute_name = (attribute.get("Name") or "").strip()
            if not attribute_name:
                continue
            values = attributes.setdefault(attribute_name, [])
            for value in attribute.findall(f"{{{SAML}}}AttributeValue"):
                text = "".join(value.itertext())
                if text.strip():
                    values.append(text.strip())
    return Assertion(
        id=assertion.get("ID", ""),
        name_id=name_id,
        name_id_format=name_format,
        authn_instant=authn_instant,
        expires_at=min(ends),
        attributes=attributes,
    )


def validate(saml_response: str, expected: Expected) -> Assertion:
    """A Response posted to our ACS, checked as ADR-0100 says, or SamlError saying why not."""
    root = _parse(_decode(saml_response), MAX_RESPONSE_BYTES)
    if root.tag != f"{{{SAMLP}}}Response":
        raise SamlError("the answer isn't a SAML Response")
    _no_duplicate_ids(root)
    if root.find(f"{{{SAML}}}EncryptedAssertion") is not None or any(
        True for _ in root.iter(f"{{{XENC}}}EncryptedData")
    ):
        raise SamlError("encrypted assertions aren't accepted")
    if not expected.certificates:
        raise SamlError("the connection has no signing certificate")
    response = root
    if _signature(root):
        response = _verified(root, expected.certificates)
    # First what the provider says: an answer that turns the person down holds no assertion.
    _check_response(response, expected)
    assertions = response.findall(f"{{{SAML}}}Assertion")
    if len(assertions) != 1:
        raise SamlError("the answer must hold exactly one assertion")
    assertion = assertions[0]
    if _signature(assertion):
        assertion = _verified(assertion, expected.certificates)
    elif response is root:
        raise SamlError("the answer isn't signed")
    return _check_assertion(assertion, expected)


__all__ = [
    "EMAIL_ATTRIBUTES",
    "EMAIL_FORMAT",
    "FAMILY_NAME_ATTRIBUTES",
    "GIVEN_NAME_ATTRIBUTES",
    "MAX_RESPONSE_BYTES",
    "NAME_ATTRIBUTES",
    "PERSISTENT_FORMAT",
    "POST_BINDING",
    "REDIRECT_BINDING",
    "Assertion",
    "Expected",
    "IdpMetadata",
    "SamlError",
    "authn_request",
    "new_request_id",
    "normalise_certificate",
    "parse_metadata",
    "redirect_url",
    "sp_metadata",
    "validate",
]
