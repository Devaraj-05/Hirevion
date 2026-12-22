"""An in-process SAML 2.0 identity provider for tests (D4-3, ADR-0100); the running services
never use it.

It reads an AuthnRequest the way a provider would and answers as one does after a person signs
in: a Response with one Assertion, signed (the assertion, the response, both or neither) with its
own key and certificate, which its metadata publishes. Every part can be changed, so tests can
play an attacker.
"""

from __future__ import annotations

import base64
import secrets
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.x509.oid import NameOID
from lxml import etree
from signxml.algorithms import (
    CanonicalizationMethod,
    DigestAlgorithm,
    SignatureConstructionMethod,
    SignatureMethod,
)
from signxml.signer import XMLSigner

SAMLP = "urn:oasis:names:tc:SAML:2.0:protocol"
SAML = "urn:oasis:names:tc:SAML:2.0:assertion"
MD = "urn:oasis:names:tc:SAML:2.0:metadata"
DS = "http://www.w3.org/2000/09/xmldsig#"
EMAIL = "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"
PERSISTENT = "urn:oasis:names:tc:SAML:2.0:nameid-format:persistent"
TRANSIENT = "urn:oasis:names:tc:SAML:2.0:nameid-format:transient"
BEARER = "urn:oasis:names:tc:SAML:2.0:cm:bearer"
SUCCESS = "urn:oasis:names:tc:SAML:2.0:status:Success"
REDIRECT = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect"
POST = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"


def instant(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def key_and_certificate(
    common_name: str, *, valid_from: datetime | None = None, days: int = 365
) -> tuple[RSAPrivateKey, str]:
    """A new RSA key and a self-signed certificate for it, as PEM."""
    # A pretend provider's throwaway key, for tests and local runs.
    # nosemgrep: python.cryptography.security.insufficient-rsa-key-size.insufficient-rsa-key-size  # noqa: E501
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    start = valid_from or datetime.now(UTC) - timedelta(days=1)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=days))
        .sign(key, hashes.SHA256())
    )
    return key, certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")


def _bare(pem: str) -> str:
    """A PEM certificate's base64 body, as metadata and KeyInfo carry it."""
    return "".join(line for line in pem.splitlines() if line and not line.startswith("-----"))


@dataclass(frozen=True)
class Request:
    """What the provider reads from an AuthnRequest."""

    id: str
    acs_url: str
    relay_state: str
    force_authn: bool
    issuer: str
    destination: str


def _make_key() -> tuple[RSAPrivateKey, str]:
    return key_and_certificate("idp.example.test")


@dataclass
class FakeSamlIdp:
    entity_id: str = "https://idp.example.test/saml"
    sso_url: str = "https://idp.example.test/saml/sso"
    _pair: tuple[RSAPrivateKey, str] = field(default_factory=_make_key)

    @property
    def key(self) -> RSAPrivateKey:
        return self._pair[0]

    @property
    def certificate(self) -> str:
        return self._pair[1]

    # What the provider publishes

    def metadata(self, *, bindings: tuple[str, ...] = (REDIRECT, POST)) -> str:
        root = etree.Element(f"{{{MD}}}EntityDescriptor", nsmap={"md": MD, "ds": DS})
        root.set("entityID", self.entity_id)
        idp = etree.SubElement(root, f"{{{MD}}}IDPSSODescriptor")
        idp.set("protocolSupportEnumeration", SAMLP)
        descriptor = etree.SubElement(idp, f"{{{MD}}}KeyDescriptor")
        descriptor.set("use", "signing")
        info = etree.SubElement(descriptor, f"{{{DS}}}KeyInfo")
        data = etree.SubElement(info, f"{{{DS}}}X509Data")
        etree.SubElement(data, f"{{{DS}}}X509Certificate").text = _bare(self.certificate)
        for binding in bindings:
            service = etree.SubElement(idp, f"{{{MD}}}SingleSignOnService")
            service.set("Binding", binding)
            service.set("Location", self.sso_url)
        return str(etree.tostring(root, xml_declaration=True, encoding="UTF-8").decode("utf-8"))

    # Reading the request

    def read(self, redirect_url: str) -> Request:
        query = parse_qs(urlsplit(redirect_url).query)
        packed = base64.b64decode(query["SAMLRequest"][0])
        request = etree.fromstring(zlib.decompress(packed, -15))
        issuer = request.find(f"{{{SAML}}}Issuer")
        return Request(
            id=request.get("ID", ""),
            acs_url=request.get("AssertionConsumerServiceURL", ""),
            relay_state=query.get("RelayState", [""])[0],
            force_authn=request.get("ForceAuthn") == "true",
            issuer=issuer.text if issuer is not None and issuer.text else "",
            destination=request.get("Destination", ""),
        )

    # Answering

    def assertion(
        self,
        request: Request,
        *,
        audience: str,
        name_id: str,
        name_id_format: str = EMAIL,
        attributes: dict[str, list[str]] | None = None,
        now: datetime | None = None,
        issuer: str | None = None,
        lifetime: timedelta = timedelta(minutes=5),
        authn_instant: datetime | None = None,
        recipient: str | None = None,
        in_response_to: str | None = None,
        audience_restriction: bool = True,
        bearer: bool = True,
    ) -> etree._Element:
        moment = now or datetime.now(UTC)
        root = etree.Element(f"{{{SAML}}}Assertion", nsmap={"saml": SAML})
        root.set("ID", f"_a{secrets.token_hex(16)}")
        root.set("Version", "2.0")
        root.set("IssueInstant", instant(moment))
        etree.SubElement(root, f"{{{SAML}}}Issuer").text = issuer or self.entity_id
        subject = etree.SubElement(root, f"{{{SAML}}}Subject")
        name = etree.SubElement(subject, f"{{{SAML}}}NameID")
        name.set("Format", name_id_format)
        name.text = name_id
        confirmation = etree.SubElement(subject, f"{{{SAML}}}SubjectConfirmation")
        confirmation.set(
            "Method", BEARER if bearer else "urn:oasis:names:tc:SAML:2.0:cm:sender-vouches"
        )
        data = etree.SubElement(confirmation, f"{{{SAML}}}SubjectConfirmationData")
        data.set("InResponseTo", in_response_to if in_response_to is not None else request.id)
        data.set("NotOnOrAfter", instant(moment + lifetime))
        data.set("Recipient", recipient if recipient is not None else request.acs_url)
        conditions = etree.SubElement(root, f"{{{SAML}}}Conditions")
        conditions.set("NotBefore", instant(moment - timedelta(seconds=30)))
        conditions.set("NotOnOrAfter", instant(moment + lifetime))
        if audience_restriction:
            restriction = etree.SubElement(conditions, f"{{{SAML}}}AudienceRestriction")
            etree.SubElement(restriction, f"{{{SAML}}}Audience").text = audience
        statement = etree.SubElement(root, f"{{{SAML}}}AuthnStatement")
        statement.set("AuthnInstant", instant(authn_instant or moment))
        statement.set("SessionIndex", f"_s{secrets.token_hex(8)}")
        context = etree.SubElement(statement, f"{{{SAML}}}AuthnContext")
        etree.SubElement(
            context, f"{{{SAML}}}AuthnContextClassRef"
        ).text = "urn:oasis:names:tc:SAML:2.0:ac:classes:PasswordProtectedTransport"
        if attributes:
            values = etree.SubElement(root, f"{{{SAML}}}AttributeStatement")
            for attribute_name, items in attributes.items():
                attribute = etree.SubElement(values, f"{{{SAML}}}Attribute")
                attribute.set("Name", attribute_name)
                for item in items:
                    etree.SubElement(attribute, f"{{{SAML}}}AttributeValue").text = item
        return root

    def response(
        self,
        request: Request,
        assertion: etree._Element | None,
        *,
        now: datetime | None = None,
        status: str = SUCCESS,
        second_status: str | None = None,
        destination: str | None = None,
        in_response_to: str | None = None,
        issuer: str | None = None,
    ) -> etree._Element:
        moment = now or datetime.now(UTC)
        root = etree.Element(f"{{{SAMLP}}}Response", nsmap={"samlp": SAMLP, "saml": SAML})
        root.set("ID", f"_r{secrets.token_hex(16)}")
        root.set("Version", "2.0")
        root.set("IssueInstant", instant(moment))
        root.set("Destination", destination if destination is not None else request.acs_url)
        root.set("InResponseTo", in_response_to if in_response_to is not None else request.id)
        etree.SubElement(root, f"{{{SAML}}}Issuer").text = issuer or self.entity_id
        state = etree.SubElement(root, f"{{{SAMLP}}}Status")
        code = etree.SubElement(state, f"{{{SAMLP}}}StatusCode")
        code.set("Value", status)
        if second_status:
            etree.SubElement(code, f"{{{SAMLP}}}StatusCode").set("Value", second_status)
        if assertion is not None:
            root.append(assertion)
        return root

    def sign(
        self,
        element: etree._Element,
        *,
        key: Any = None,
        certificate: str | None = None,
        algorithm: SignatureMethod = SignatureMethod.RSA_SHA256,
        digest: DigestAlgorithm = DigestAlgorithm.SHA256,
    ) -> etree._Element:
        """`element` signed as a provider signs: enveloped, exclusive canonicalisation, the
        signature right after the Issuer."""
        placeholder = etree.Element(f"{{{DS}}}Signature", nsmap={"ds": DS})
        placeholder.set("Id", "placeholder")
        issuer = element.find(f"{{{SAML}}}Issuer")
        if issuer is not None:
            issuer.addnext(placeholder)
        else:
            element.insert(0, placeholder)
        signer = XMLSigner(
            method=SignatureConstructionMethod.enveloped,
            signature_algorithm=algorithm,
            digest_algorithm=digest,
            c14n_algorithm=CanonicalizationMethod.EXCLUSIVE_XML_CANONICALIZATION_1_0,
        )
        return signer.sign(
            element,
            key=key if key is not None else self.key,
            cert=certificate if certificate is not None else self.certificate,
            reference_uri=f"#{element.get('ID')}",
            id_attribute="ID",
        )

    def post(
        self,
        request: Request,
        *,
        audience: str,
        name_id: str,
        sign: str = "assertion",
        now: datetime | None = None,
        **changes: Any,
    ) -> str:
        """The SAMLResponse form field: a signed answer to `request`. One that turns the person
        down holds no assertion, as with real providers."""
        response_changes: dict[str, Any] = {
            name: changes.pop(name)
            for name in ("status", "second_status", "destination", "in_response_to_response")
            if name in changes
        }
        if "in_response_to_response" in response_changes:
            response_changes["in_response_to"] = response_changes.pop("in_response_to_response")
        assertion = None
        if response_changes.get("status", SUCCESS) == SUCCESS:
            assertion = self.assertion(
                request, audience=audience, name_id=name_id, now=now, **changes
            )
            if sign in ("assertion", "both"):
                assertion = self.sign(assertion)
        response = self.response(request, assertion, now=now, **response_changes)
        if sign in ("response", "both"):
            response = self.sign(response)
        return encode(response)


def encode(element: etree._Element) -> str:
    return base64.b64encode(etree.tostring(element)).decode("ascii")


def decode(value: str) -> etree._Element:
    return etree.fromstring(base64.b64decode(value))


__all__ = [
    "BEARER",
    "DS",
    "EMAIL",
    "MD",
    "PERSISTENT",
    "POST",
    "REDIRECT",
    "SAML",
    "SAMLP",
    "SUCCESS",
    "TRANSIENT",
    "FakeSamlIdp",
    "Request",
    "decode",
    "encode",
    "instant",
    "key_and_certificate",
]
