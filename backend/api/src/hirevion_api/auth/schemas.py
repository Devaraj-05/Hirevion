"""Request and response bodies of `/api/v1/auth/*`."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, WithJsonSchema, model_validator

from hirevion_core.identity.permissions import PERMISSIONS

# A permission name; the OpenAPI document lists them all, so the generated client types the
# catalogue and the web app's own list is checked against it at compile time.
Permission = Annotated[str, WithJsonSchema({"type": "string", "enum": list(PERMISSIONS)})]

Email = Annotated[str, Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")]
# Long enough for any acceptable password; the policy does the real checking.
Password = Annotated[str, Field(min_length=1, max_length=1024)]
Token = Annotated[str, Field(min_length=1, max_length=256)]


class LoginRequest(BaseModel):
    email: Email
    password: Password


class SessionUser(BaseModel):
    id: UUID
    name: str
    email: str


class SessionOrganization(BaseModel):
    id: UUID
    name: str
    # Branding (D5-4b, ADR-0060): the name candidates see, the accent, and the logo's path.
    display_name: str
    accent_color: str
    logo_url: str | None


class SessionSignIn(BaseModel):
    """How the user can sign in and confirm a sensitive change (D4-2 and D4-5, ADR-0087,
    ADR-0102)."""

    password: bool = Field(
        description=(
            "The user's password works: they have one (accounts made by single sign-on have "
            "none) and their organisation's SSO-only mode doesn't cover them."
        )
    )
    sso: bool = Field(
        description="The user can confirm through their organisation's single sign-on instead."
    )
    passkey: bool = Field(
        default=False,
        description="The user has a passkey that works (the SSO-only mode turns them off).",
    )
    sso_only: bool = Field(
        default=False,
        description="The organisation signs this user in only through its identity provider.",
    )


class SessionResponse(BaseModel):
    """The signed-in session (ADR-0012). `organization` is null for platform super admins."""

    user: SessionUser
    organization: SessionOrganization | None
    roles: list[str] = Field(description="The user's system roles, by key.")
    custom_roles: list[str] = Field(
        default_factory=list, description="The user's custom roles, by name."
    )
    permissions: list[Permission]
    sign_in: SessionSignIn = Field(default_factory=lambda: SessionSignIn(password=True, sso=False))


class SessionItem(BaseModel):
    id: UUID
    created_at: datetime
    last_seen_at: datetime
    ip: str | None
    user_agent: str | None
    current: bool = Field(description="This browser's own session.")


class PasswordChangeRequest(BaseModel):
    current_password: Password
    new_password: Password


class StepUpRequest(BaseModel):
    password: Password


class ForgotPasswordRequest(BaseModel):
    email: Email


class TokenPasswordRequest(BaseModel):
    token: Token
    password: Password


class EmailChangeRequest(BaseModel):
    new_email: Email
    password: Password


class EmailVerifyRequest(BaseModel):
    token: Token


# Two-step sign-in (D4-1 SP-19, ADR-0086).

# Six digits, optionally read in two halves ("123 456").
Code = Annotated[str, Field(min_length=6, max_length=7, pattern=r"^\d{3} ?\d{3}$")]
RecoveryCode = Annotated[str, Field(min_length=10, max_length=32)]


class MfaLoginRequest(BaseModel):
    """The second step of a sign-in: a code from the authenticator app or a recovery code."""

    challenge: Token
    code: Code | None = None
    recovery_code: RecoveryCode | None = None

    @model_validator(mode="after")
    def _one_of(self) -> MfaLoginRequest:
        if (self.code is None) == (self.recovery_code is None):
            raise ValueError("give either a code or a recovery code")
        return self


class MfaChallengeRequest(BaseModel):
    challenge: Token


class MfaChallengeCodeRequest(BaseModel):
    challenge: Token
    code: Code


class MfaCodeRequest(BaseModel):
    code: Code


class MfaSetupResponse(BaseModel):
    """What an authenticator app needs. Shown only to the user setting it up."""

    secret: str = Field(description="The secret in base32, to type in by hand.")
    otpauth_uri: str
    qr_svg: str = Field(
        description="The URI as a QR code: a self-contained SVG, shown as an image."
    )


class RecoveryCodesResponse(BaseModel):
    recovery_codes: list[str] = Field(description="Shown this once; each works once.")


class MfaStatusResponse(BaseModel):
    enabled: bool
    enabled_at: datetime | None
    required: bool = Field(description="Whether the user must keep it on.")
    recovery_codes_left: int
