"""A software passkey for tests (D4-5, ADR-0102): a P-256 key that answers WebAuthn's
`create()` with a `none` attestation and `get()` with a signed assertion, as a browser and its
authenticator would. It takes the JSON options the server sends and returns the JSON the web app
posts back. Never used outside tests."""

from __future__ import annotations

import hashlib
import json
import os
import struct
from collections.abc import Mapping
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.encode_cbor import encode_cbor

USER_PRESENT, USER_VERIFIED, BACKUP_ELIGIBLE, BACKED_UP, ATTESTED = 0x01, 0x04, 0x08, 0x10, 0x40


def _b64(data: bytes) -> str:
    return bytes_to_base64url(data)


class FakeAuthenticator:
    def __init__(
        self,
        *,
        origin: str,
        user_verified: bool = True,
        backed_up: bool = False,
        counts: bool = True,
    ) -> None:
        # A pretend authenticator, for tests: WebAuthn's ES256 is P-256.
        # nosemgrep: python.cryptography.security.insufficient-ec-key-size.insufficient-ec-key-size
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(16)
        self.origin = origin
        self.user_verified = user_verified
        self.backed_up = backed_up
        self.counts = counts
        """Platform passkeys (synced ones) keep their counter at 0."""
        self.sign_count = 0
        self.user_handle: bytes | None = None

    def clone(self) -> FakeAuthenticator:
        """Another authenticator with the same key and counter: a copied credential."""
        twin = FakeAuthenticator(origin=self.origin, user_verified=self.user_verified)
        twin.key, twin.credential_id = self.key, self.credential_id
        twin.sign_count, twin.user_handle, twin.counts = self.sign_count, self.user_handle, True
        return twin

    def _flags(self, attested: bool) -> bytes:
        flags = USER_PRESENT | (USER_VERIFIED if self.user_verified else 0)
        if self.backed_up:
            flags |= BACKUP_ELIGIBLE | BACKED_UP
        return bytes([flags | (ATTESTED if attested else 0)])

    def _public_key(self) -> bytes:
        numbers = self.key.public_key().public_numbers()
        return encode_cbor(
            {
                1: 2,  # kty: EC2
                3: -7,  # alg: ES256
                -1: 1,  # crv: P-256
                -2: numbers.x.to_bytes(32, "big"),
                -3: numbers.y.to_bytes(32, "big"),
            }
        )

    def _client_data(self, kind: str, challenge: str, origin: str | None) -> bytes:
        return json.dumps(
            {
                "type": kind,
                "challenge": challenge,
                "origin": origin or self.origin,
                "crossOrigin": False,
            }
        ).encode()

    def create(
        self, options: Mapping[str, Any], *, origin: str | None = None, rp_id: str | None = None
    ) -> dict[str, Any]:
        """`navigator.credentials.create()` with the server's creation options."""
        rp = rp_id or options["rp"]["id"]
        self.user_handle = base64url_to_bytes(options["user"]["id"])
        authenticator_data = (
            hashlib.sha256(rp.encode()).digest()
            + self._flags(attested=True)
            + struct.pack(">I", self.sign_count)
            + bytes(16)  # AAGUID: none
            + struct.pack(">H", len(self.credential_id))
            + self.credential_id
            + self._public_key()
        )
        attestation = encode_cbor({"fmt": "none", "attStmt": {}, "authData": authenticator_data})
        client_data = self._client_data("webauthn.create", options["challenge"], origin)
        credential_id = _b64(self.credential_id)
        return {
            "id": credential_id,
            "rawId": credential_id,
            "type": "public-key",
            "response": {
                "clientDataJSON": _b64(client_data),
                "attestationObject": _b64(attestation),
                "transports": ["hybrid", "internal"],
            },
            "clientExtensionResults": {},
            "authenticatorAttachment": "platform",
        }

    def get(
        self, options: Mapping[str, Any], *, origin: str | None = None, rp_id: str | None = None
    ) -> dict[str, Any]:
        """`navigator.credentials.get()` with the server's request options."""
        rp = rp_id or options["rpId"]
        if self.counts:
            self.sign_count += 1
        authenticator_data = (
            hashlib.sha256(rp.encode()).digest()
            + self._flags(attested=False)
            + struct.pack(">I", self.sign_count)
        )
        client_data = self._client_data("webauthn.get", options["challenge"], origin)
        signature = self.key.sign(
            authenticator_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256())
        )
        credential_id = _b64(self.credential_id)
        return {
            "id": credential_id,
            "rawId": credential_id,
            "type": "public-key",
            "response": {
                "clientDataJSON": _b64(client_data),
                "authenticatorData": _b64(authenticator_data),
                "signature": _b64(signature),
                "userHandle": _b64(self.user_handle) if self.user_handle else None,
            },
            "clientExtensionResults": {},
            "authenticatorAttachment": "platform",
        }
