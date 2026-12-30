"""What an organisation asks for, and what is left of it once the candidate has answered.

An interview keeps the rule it was scheduled with (`policy["identity_check"]`, PRD §80). A
candidate may refuse the photo or the ID photo (`choices.with_choices`), and then shows who they
are to a person another way.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid
from hirevion_core.identity_check.seal import photos_key
from hirevion_core.interview_session.choices import offered
from hirevion_core.models import OrganizationSettings
from hirevion_core.models.identity_check import IDENTITY_DOCUMENTS, IDENTITY_MODES

OFF = "off"
SETTINGS_MODES = (OFF, *IDENTITY_MODES)
AADHAAR = "aadhaar"
PURPOSES = ("identity_photo", "identity_document")
"""The two consents: the face photo with the interview's stills, and the photo of the ID."""


def settings_of(stored: Mapping[str, Any] | None) -> dict[str, Any]:
    """The organisation's choice. Nothing is asked for until it chooses: a photo of a person and
    of their ID isn't collected by default."""
    stored = stored or {}
    mode = stored.get("mode")
    return {
        "mode": mode if mode in SETTINGS_MODES else OFF,
        "accept_aadhaar": bool(stored.get("accept_aadhaar", False)),
    }


async def get_settings(session: AsyncSession, organization_id: UUID) -> dict[str, Any]:
    row = await session.get(OrganizationSettings, organization_id)
    return settings_of(row.identity_check if row is not None else None)


async def set_settings(
    session: AsyncSession, actor: Actor, *, mode: str, accept_aadhaar: bool
) -> dict[str, Any]:
    """For interviews scheduled from now on; audited. It can't be switched on where the pictures
    couldn't be encrypted."""
    from hirevion_core.proctoring.admin import locked_settings

    if mode not in SETTINGS_MODES:
        raise Invalid("invalid-mode", "Choose off, photo or photo_and_id", field="mode")
    if mode != OFF:
        photos_key()
    row = await locked_settings(session, actor.organization_id)
    before = settings_of(row.identity_check)
    after = {"mode": mode, "accept_aadhaar": accept_aadhaar}
    row.identity_check, row.updated_by = after, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "identity_check.settings_changed",
        "organization",
        actor.organization_id,
        details={"before": before, "after": after},
    )
    return after


async def rule_for_new_interview(session: AsyncSession, organization_id: UUID) -> dict[str, Any]:
    """The part of a new interview's policy that says what it asks for; empty when nothing."""
    chosen = await get_settings(session, organization_id)
    if chosen["mode"] == OFF:
        return {}
    documents = [d for d in IDENTITY_DOCUMENTS if d != AADHAAR or chosen["accept_aadhaar"]]
    return {
        "identity_check": {
            "mode": chosen["mode"],
            "documents": documents if chosen["mode"] == "photo_and_id" else [],
        }
    }


def _rule(policy: Mapping[str, Any]) -> dict[str, Any]:
    return dict(policy.get("identity_check") or {})


def mode_of(policy: Mapping[str, Any]) -> str:
    """What the candidate still agreed to."""
    return str(_rule(policy).get("mode") or OFF)


def asked_mode(policy: Mapping[str, Any]) -> str:
    """What the team asks for, whatever the candidate refused."""
    return mode_of(offered(policy))


def documents_of(policy: Mapping[str, Any]) -> list[str]:
    return [str(name) for name in _rule(policy).get("documents") or []]


def needed(mode: str) -> tuple[str, ...]:
    """The pictures to take before the interview starts."""
    if mode == OFF:
        return ()
    return ("face", "document") if mode == "photo_and_id" else ("face",)
