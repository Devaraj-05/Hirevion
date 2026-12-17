"""Identity settings (`HV_SESSION_*`, `HV_HIBP_ENABLED`, `HV_WEB_ORIGIN`, ...)."""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlsplit

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from hirevion_core.settings import repo_env_file


class IdentitySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HV_", extra="ignore", hide_input_in_errors=True)

    session_idle_minutes: int = 30
    session_absolute_hours: int = 12
    # Off in CI and tests: the bundled list still applies.
    hibp_enabled: bool = True
    # Where the links in emails point (the recruiter app).
    web_origin: str = "https://app.hirevion.localhost"
    # The candidate portal (SP-07b): invitation links point here.
    candidate_origin: str = "https://candidate.hirevion.localhost"
    # How long a candidate's set-password link works (an invitation can be for next week).
    candidate_link_hours: int = 168
    # Shown to candidates when their organisation hasn't set a support email (PRD §25).
    support_email: str = "support@hirevion.localhost"
    reset_token_minutes: int = 30
    verify_token_hours: int = 24
    set_password_token_hours: int = 72
    lockout_threshold: int = 5
    lockout_base_seconds: int = 60
    lockout_max_seconds: int = 3600
    # How long a confirmed password unlocks sensitive changes (step-up, ADR-0014).
    step_up_minutes: int = 10
    # Two-step sign-in (D4-1, ADR-0086): the key that seals TOTP secrets (32 random bytes,
    # base64; `hv env-sync` makes one), how long the code step may take, and the issuer
    # authenticator apps show.
    mfa_key: SecretStr = SecretStr("")
    mfa_challenge_minutes: int = 5
    mfa_issuer: str = "Hirevion"
    # Single sign-on (D4-2, ADR-0087): the key that seals client secrets (32 random bytes,
    # base64; `hv env-sync` makes one); providers on plain http or private addresses (the local
    # Keycloak only, never in production); more origins than `web_origin` a sign-in may return
    # to (comma-separated; the local e2e gateway); how long a sign-in at the provider may take.
    sso_key: SecretStr = SecretStr("")
    sso_allow_private: bool = False
    sso_extra_origins: str = ""
    sso_flow_minutes: int = 10
    # SAML (D4-3, ADR-0100): our entity ID, the same for every organisation's provider; empty
    # means `<web_origin>/api/v1/auth/sso/saml/metadata`, where our metadata is served.
    saml_sp_entity_id: str = ""
    # Passkeys (D4-5, ADR-0102): the WebAuthn relying party's ID; empty means the host of
    # web_origin. Passkeys are bound to it: changing it makes every registered passkey useless.
    webauthn_rp_id: str = ""

    @property
    def passkey_rp_id(self) -> str:
        return self.webauthn_rp_id.strip() or (urlsplit(self.web_origin).hostname or "localhost")

    @property
    def saml_entity_id(self) -> str:
        return self.saml_sp_entity_id.strip() or (
            f"{self.web_origin.rstrip('/')}/api/v1/auth/sso/saml/metadata"
        )

    @property
    def saml_acs_urls(self) -> list[str]:
        """Our assertion consumer service on each origin a sign-in may start from, ours first."""
        first = self.web_origin.rstrip("/")
        others = sorted(origin for origin in self.sso_origins if origin != first)
        return [f"{origin}/api/v1/auth/sso/saml/acs" for origin in (first, *others)]

    @property
    def sso_origins(self) -> frozenset[str]:
        extra = (origin.strip().rstrip("/") for origin in self.sso_extra_origins.split(","))
        return frozenset({self.web_origin.rstrip("/"), *(origin for origin in extra if origin)})

    @property
    def sso_flow_window(self) -> timedelta:
        return timedelta(minutes=self.sso_flow_minutes)

    @property
    def session_idle(self) -> timedelta:
        return timedelta(minutes=self.session_idle_minutes)

    @property
    def step_up_window(self) -> timedelta:
        return timedelta(minutes=self.step_up_minutes)

    @property
    def mfa_challenge_window(self) -> timedelta:
        return timedelta(minutes=self.mfa_challenge_minutes)

    @property
    def session_absolute(self) -> timedelta:
        return timedelta(hours=self.session_absolute_hours)


def load_identity_settings() -> IdentitySettings:
    return IdentitySettings(_env_file=repo_env_file())  # type: ignore[call-arg]
