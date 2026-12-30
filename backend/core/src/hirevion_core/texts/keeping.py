"""How long texts are kept. Apart from the rest, because the retention sweep needs nothing else of
it, and what texts need (the brand, its rules) needs the retention policy."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.models import TextMessage

KEPT = timedelta(days=180)


async def forget_old(session: AsyncSession, now: datetime) -> None:
    """Deletes texts past keeping. What a candidate agreed to stays as long as the candidate."""
    await session.execute(delete(TextMessage).where(TextMessage.created_at < now - KEPT))
