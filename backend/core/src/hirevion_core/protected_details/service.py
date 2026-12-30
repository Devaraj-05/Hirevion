"""An organisation's settings for protected details, and a candidate's own answers.

Off by default. It can't be switched on until an organisation admin confirms that legal advice was
taken, and changing the country asks for that again, because the advice was about another law."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.locales import resolve_locale
from hirevion_core.models import ProtectedDetailsSettings
from hirevion_core.protected_details import questions as asked_questions
from hirevion_core.protected_details.vault import Kept, Vault

NOTE_MAX = 1000


@dataclass(frozen=True, slots=True)
class Settings:
    enabled: bool = False
    country: str = "IN"
    questions: tuple[str, ...] = asked_questions.COUNTRIES["IN"]
    least_group: int = 10
    keep_days: int = 730
    advice_confirmed_by: UUID | None = None
    advice_confirmed_at: datetime | None = None
    advice_note: str | None = None


@dataclass(frozen=True, slots=True)
class Change:
    enabled: bool
    country: str
    questions: Sequence[str]
    least_group: int
    keep_days: int
    advice_taken: bool = False
    """The admin confirms, now, that legal advice was taken."""
    advice_note: str | None = None


def _read(row: ProtectedDetailsSettings) -> Settings:
    return Settings(
        row.enabled,
        row.country,
        tuple(row.questions),
        row.least_group,
        row.keep_days,
        row.advice_confirmed_by,
        row.advice_confirmed_at,
        row.advice_note,
    )


async def settings_of(session: AsyncSession, organization_id: UUID) -> Settings:
    row = await session.get(ProtectedDetailsSettings, organization_id)
    return _read(row) if row is not None else Settings()


async def change_settings(
    session: AsyncSession, actor: Actor, change: Change, *, vault: Vault | None = None
) -> Settings:
    chosen = asked_questions.checked_questions(change.country, change.questions)
    if change.enabled and not chosen:
        raise Invalid("questions-required", "Choose what to ask", field="questions")
    if not 5 <= change.least_group <= 100:
        raise Invalid("least-group", "Choose 5 to 100 people", field="least_group")
    if not 30 <= change.keep_days <= 3650:
        raise Invalid("days", "Keep it between 30 and 3650 days", field="keep_days")
    note = (change.advice_note or "").strip() or None
    if note is not None and len(note) > NOTE_MAX:
        raise Invalid("too-long", f"Keep this to {NOTE_MAX} characters", field="advice_note")
    if change.enabled:
        (vault or Vault()).person(actor.organization_id, actor.organization_id)  # the key is there
    row = await session.get(ProtectedDetailsSettings, actor.organization_id, with_for_update=True)
    before = _read(row) if row is not None else Settings()
    if row is None:
        row = ProtectedDetailsSettings(organization_id=actor.organization_id)
        session.add(row)
    if change.advice_taken:
        row.advice_confirmed_by, row.advice_confirmed_at = actor.user_id, datetime.now(UTC)
        row.advice_note = note
    elif change.country != before.country or before.advice_confirmed_at is None:
        if change.enabled:
            raise Conflict(
                "legal-advice-required",
                "Confirm that you took legal advice before you ask for protected details",
            )
        row.advice_confirmed_by = row.advice_confirmed_at = row.advice_note = None
    row.enabled, row.country, row.questions = change.enabled, change.country, chosen
    row.least_group, row.keep_days = change.least_group, change.keep_days
    row.updated_by = actor.user_id
    await session.flush()
    after = _read(row)
    await record(
        session,
        actor,
        "protected_details.settings_changed",
        "organization",
        actor.organization_id,
        details={
            "before": {"enabled": before.enabled, "questions": list(before.questions)},
            "after": {
                "enabled": after.enabled,
                "country": after.country,
                "questions": chosen,
                "least_group": after.least_group,
                "keep_days": after.keep_days,
            },
            "advice_confirmed": change.advice_taken,
        },
    )
    return after


# A candidate's own answers. Nothing here writes to the audit log: an entry with the person's id
# would say that they answered. The version of the notice and the day are kept with the answers.


@dataclass(frozen=True, slots=True)
class OwnAnswers:
    questions: tuple[str, ...]
    kept: Kept | None
    keep_days: int
    notice_version: str
    notice: tuple[str, ...]


async def own_answers(
    session: AsyncSession, organization_id: UUID, candidate_id: UUID, locale: str
) -> OwnAnswers | None:
    """What the portal shows; None when the organisation doesn't ask and nothing is kept, so that
    answers given before it stopped asking can still be seen and deleted."""
    settings = await settings_of(session, organization_id)
    vault = Vault()
    kept = await vault.own(session, organization_id, candidate_id) if vault.ready else None
    if kept is None and not (settings.enabled and vault.ready):
        return None
    return OwnAnswers(
        settings.questions if settings.enabled else (),
        kept,
        settings.keep_days,
        asked_questions.NOTICE_VERSION,
        asked_questions.NOTICE[resolve_locale(locale)],
    )


async def answer(
    session: AsyncSession,
    organization_id: UUID,
    candidate_id: UUID,
    answers: Mapping[str, str | None],
    *,
    agreed: bool,
    notice_version: str,
    locale: str,
) -> None:
    """Keeps the person's answers, in place of any from before. None given: nothing is kept."""
    settings = await settings_of(session, organization_id)
    if not settings.enabled:
        raise NotFound("not-asked", "This isn't asked")
    given = asked_questions.checked_answers(settings.questions, answers)
    vault = Vault()
    if not given:
        await vault.forget(session, organization_id, candidate_id)
        return
    if not agreed:
        raise Invalid("agreement-required", "Agree first, or leave it empty", field="agreed")
    if notice_version != asked_questions.NOTICE_VERSION:
        raise Conflict("notice-changed", "The notice changed; read it again")
    today = datetime.now(UTC).date()
    await vault.save(
        session,
        organization_id,
        candidate_id,
        given,
        notice_version=notice_version,
        locale=resolve_locale(locale),
        today=today,
        keep_until=today + timedelta(days=settings.keep_days),
    )


async def forget(session: AsyncSession, organization_id: UUID, candidate_id: UUID) -> bool:
    """Deletes the person's answers: at their word, or because everything about them goes. A legal
    hold doesn't keep them: nobody could use them about a person."""
    return await Vault().forget(session, organization_id, candidate_id)
