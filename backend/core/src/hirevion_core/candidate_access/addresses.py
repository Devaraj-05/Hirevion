"""Putting a candidate's email address right (Q44; ADR-0121): it bounced, or the resume had it
wrong. Their sign-in goes with it. One already in use starts over at the new address, with the
emailed link: whoever reads the new mailbox proves it, and the old password and sessions end."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.candidate_access.accounts import revoke_candidate_tokens
from hirevion_core.candidate_portal.sessions import revoke_portal_sessions
from hirevion_core.candidates import search
from hirevion_core.models import Candidate, CandidateAccount, CandidateRefreshToken, Interview

ADDRESS_MAX = 254
_ADDRESS = re.compile(r"[^@\s<>\"',;:]+@[^@\s<>\"',;:.]+(\.[^@\s<>\"',;:.]+)+")


async def change_address(
    session: AsyncSession, actor: Actor, candidate: Candidate, address: str
) -> None:
    address = address.strip()
    if len(address) > ADDRESS_MAX or not address.isascii() or not _ADDRESS.fullmatch(address):
        raise Invalid("invalid-email", "Enter a valid email address", field="email")
    if candidate.email and candidate.email.casefold() == address.casefold():
        raise Conflict("same-email", "This is already their address", field="email")
    if await session.scalar(
        select(Interview.id)
        .where(
            Interview.candidate_id == candidate.id,
            Interview.status.in_(("in_progress", "interrupted")),
        )
        .limit(1)
    ):
        raise Conflict("interview-live", "They are in an interview now; change it afterwards")
    had_one = candidate.email is not None
    account = await session.scalar(
        select(CandidateAccount)
        .where(CandidateAccount.candidate_id == candidate.id)
        .with_for_update()
    )
    now = datetime.now(UTC)
    try:
        async with session.begin_nested():
            candidate.email = address
            if account is not None:
                account.email = address
                account.email_verified_at = None
            await session.flush()
    except IntegrityError as error:
        raise Conflict(
            "email-taken", "Another candidate has this email address", field="email"
        ) from error
    if account is not None:
        await revoke_candidate_tokens(session, account.id, now=now)
        await revoke_portal_sessions(session, account_id=account.id, now=now)
        await session.execute(
            update(CandidateRefreshToken)
            .where(
                CandidateRefreshToken.account_id == account.id,
                CandidateRefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        if account.status == "active":
            account.status, account.password_hash = "invited", None
    await search.refresh(session, candidate.id)
    await record(
        session,
        actor,
        "candidate.address_changed",
        "candidate",
        candidate.id,
        details={"had_one": had_one, "signed_up": account is not None},
    )
    await session.flush()
