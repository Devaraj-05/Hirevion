"""SCIM compliance (D4-4's exit criterion, ADR-0101): the whole contract of scim2-tester, an
independent RFC 7643/7644 checker, against the API in-process, as an organisation's provider
would call it with its token.

scim2-tester discovers the service (ServiceProviderConfig, ResourceTypes, Schemas), then for
Users and Groups creates, reads, lists, searches, projects, replaces, patches (add, replace,
remove) and deletes resources made of random values, and checks the rejections (invalid JSON,
missing required attributes, removing a required attribute) and the 404 of a random URL. Each
check is a subtest; a deviation from a recommendation warns, an error fails.

Its sync client talks to the app through Starlette's test client, whose single event loop also
holds the database and Valkey connections and the seeding.
"""

import os
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlunsplit
from wsgiref.headers import Headers

import pytest
from redis.asyncio import Redis
from scim2_client import BaseSyncSCIMClient
from scim2_client.engines.inprocess import (
    InProcessResponse,
    _check_base_url,
    _prepare_request,
    _stays_under_base_url,
)
from scim2_tester.testing import ScimServerContract
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from starlette.testclient import TestClient

from hirevion_api.app import create_app
from hirevion_api.settings import ApiSettings
from hirevion_core.access.actor import Actor
from hirevion_core.db.session import Database, create_database
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.roles import ensure_system_roles
from hirevion_core.identity.scim.token import issue_token
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7
from hirevion_core.settings import CoreSettings

pytestmark = pytest.mark.db

TEST_VALKEY_DB = int(os.environ.get("HV_TEST_VALKEY_DB", "15"))
ORIGIN = "https://app.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN)
BASE = f"{ORIGIN}/api/v1/scim/v2"


class StarletteScimClient(BaseSyncSCIMClient):
    """scim2-client's in-process engine, over Starlette's test client (an ASGI app)."""

    def __init__(self, client: TestClient, base_url: str, headers: dict[str, str]) -> None:
        super().__init__()
        self.client = client
        self.base_url = _check_base_url(base_url)
        self.headers = headers

    def _stays_under_base_url(self, endpoint: str) -> bool:
        return _stays_under_base_url(self.base_url, endpoint)

    def _parse_json(self, response: Any) -> Any:
        return response.json()

    def request(self, method: str, url: str, **kwargs: Any) -> InProcessResponse:
        prepared = _prepare_request(self.base_url, self.headers, method, url, **kwargs)
        answer = self.client.request(
            prepared.method,
            urlunsplit(prepared.url),
            headers=prepared.headers,
            content=prepared.body,
        )
        return InProcessResponse(
            status_code=answer.status_code,
            headers=Headers(list(answer.headers.items())),
            content=answer.content,
        )


async def _seed(settings: CoreSettings, database: str, db: Database) -> str:
    """An organisation with an active admin (so the last-admin rule never interferes), and its
    SCIM token."""
    organization_id, admin_id = uuid7(), uuid7()
    engine = create_async_engine(settings.database_url("admin", database))
    try:
        async with AsyncSession(engine) as session, session.begin():
            await session.execute(
                text(
                    "INSERT INTO organizations (id, name, slug) VALUES (:id, 'Compliance', :slug)"
                ),
                {"id": organization_id, "slug": f"compliance-{organization_id.hex[-12:]}"},
            )
            await ensure_system_roles(session, organization_id)
            await session.execute(
                text(
                    "INSERT INTO users (id, organization_id, email, name, status) "
                    "VALUES (:id, :org, :email, 'Admin', 'active')"
                ),
                {"id": admin_id, "org": organization_id, "email": f"admin-{admin_id.hex}@x.test"},
            )
            await session.execute(
                text(
                    "INSERT INTO user_roles (organization_id, user_id, role_id) "
                    "SELECT :org, :user, id FROM roles "
                    "WHERE organization_id = :org AND key = 'org_admin'"
                ),
                {"org": organization_id, "user": admin_id},
            )
    finally:
        await engine.dispose()
    actor = Actor(admin_id, organization_id, frozenset(permissions_for(["org_admin"])))
    async with db.tenant(organization_id) as session:
        return (await issue_token(session, actor)).key


class TestScimCompliance(ScimServerContract):
    @pytest.fixture
    def scim_client(
        self, core_settings: CoreSettings, migrated_database: str
    ) -> Iterator[BaseSyncSCIMClient]:
        db = create_database(core_settings, "app", migrated_database)
        redis = Redis.from_url(core_settings.valkey_url(TEST_VALKEY_DB), decode_responses=True)
        app = create_app(
            ApiSettings(allowed_origins=ORIGIN, run_workers=False, ip_rate_limit=100_000),
            db=db,
            redis=redis,
            identity=IDENTITY,
        )
        with TestClient(
            app, base_url=ORIGIN, raise_server_exceptions=False, client=("127.0.0.1", 50000)
        ) as client:
            token = client.portal.call(_seed, core_settings, migrated_database, db)
            yield StarletteScimClient(client, BASE, {"Authorization": f"Bearer {token}"})
            client.portal.call(db.dispose)
            client.portal.call(redis.aclose)
