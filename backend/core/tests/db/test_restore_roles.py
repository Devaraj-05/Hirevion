"""A backup is restored on a server that never had the database, so every role it names has to be
made first. The daily test restores on the same server, where a forgotten one wouldn't show."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.backups.restore import ROLES

pytestmark = pytest.mark.db

# Owners, grants and policies: what the server itself keeps so that no used role can be dropped.
NAMED = text(
    """
    SELECT DISTINCT r.rolname FROM pg_shdepend d
    JOIN pg_roles r ON r.oid = d.refobjid
    WHERE d.refclassid = 'pg_authid'::regclass
      AND d.dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
      AND r.rolname <> current_user
    """
)


async def test_the_restore_makes_every_role_the_database_names(admin_engine: AsyncEngine) -> None:
    async with admin_engine.connect() as conn:
        named = set((await conn.execute(NAMED)).scalars())
    assert named == set(ROLES)
