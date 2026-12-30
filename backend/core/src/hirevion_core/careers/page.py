"""An organisation's careers page: its settings, and finding it by its address.

The page is public and is reached by its address alone (`/careers/<slug>` on the candidates' host),
so it is looked up before the organisation is known, through `careers_page_organization`, which
gives back only the id of an active organisation whose page is switched on. Everything after that
runs in the organisation's own tenant.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.branding import Brand, brand
from hirevion_core.candidates import future_jobs
from hirevion_core.db.session import Database
from hirevion_core.governance.retention import get_policy
from hirevion_core.models import CareersPage, Organization

INTRO_MAX = 4_000
URL_MAX = 500
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{1,58}[a-z0-9]")
# Addresses the site itself uses, or that would look like the product speaking.
RESERVED = frozenset(
    {"admin", "api", "app", "apply", "careers", "confirm", "confirmations", "help", "hirevion"}
    | {"jobs", "login", "notices", "robots", "sent", "sitemap", "support", "www"}
)


@dataclass(frozen=True, slots=True)
class PageSettings:
    slug: str
    enabled: bool
    intro: str
    privacy_url: str | None
    saved: bool
    """False while nobody has saved it: the address is then a suggestion."""


@dataclass(frozen=True, slots=True)
class PublicPage:
    """What anyone may see of the organisation."""

    organization_id: UUID
    slug: str
    brand: Brand
    website: str | None
    country: str
    timezone: str
    intro: str
    privacy_url: str | None
    support_email: str | None
    future_days: int
    """How long someone who agrees to be kept for later jobs is kept (ADR-0144)."""


def suggested_slug(organization: Organization) -> str:
    """An address made from the organisation's own short name."""
    base = re.sub(r"[^a-z0-9]+", "-", organization.slug.lower()).strip("-")[:60].strip("-")
    return base if _SLUG.fullmatch(base) and base not in RESERVED else f"{base or 'our'}-jobs"[:60]


def check_slug(value: str) -> str:
    slug = value.strip().lower()
    if not _SLUG.fullmatch(slug) or "--" in slug:
        raise Invalid(
            "slug-invalid",
            "Use 3 to 60 small letters, numbers and single hyphens",
            field="slug",
        )
    if slug in RESERVED:
        raise Invalid("slug-reserved", "Choose another address", field="slug")
    return slug


def check_url(value: str | None) -> str | None:
    url = (value or "").strip()
    if not url:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        parts, host = None, None
    if (
        parts is None
        or parts.scheme != "https"
        or not host
        or parts.username is not None
        or len(url) > URL_MAX
        or not url.isprintable()
        or " " in url
    ):
        raise Invalid(
            "url-invalid", "Give the whole address, starting with https://", field="privacy_url"
        )
    return url


async def get_settings(session: AsyncSession, organization_id: UUID) -> PageSettings:
    row = await session.get(CareersPage, organization_id)
    if row is None:
        organization = await session.get_one(Organization, organization_id)
        return PageSettings(suggested_slug(organization), False, "", None, False)
    return PageSettings(row.slug, row.enabled, row.intro, row.privacy_url, True)


async def save_settings(
    session: AsyncSession,
    actor: Actor,
    *,
    slug: str,
    enabled: bool,
    intro: str,
    privacy_url: str | None,
) -> PageSettings:
    """Saves the page; audited. A taken address is refused without saying whose it is."""
    slug, intro, url = check_slug(slug), intro.strip(), check_url(privacy_url)
    if len(intro) > INTRO_MAX:
        raise Invalid("too-long", f"Use at most {INTRO_MAX:,} characters", field="intro")
    row = await session.get(CareersPage, actor.organization_id, with_for_update=True)
    before = {"slug": row.slug, "enabled": row.enabled} if row is not None else None
    try:
        async with session.begin_nested():
            if row is None:
                row = CareersPage(organization_id=actor.organization_id, slug=slug)
                session.add(row)
            row.slug, row.enabled = slug, enabled
            row.intro, row.privacy_url = intro, url
            row.updated_by = actor.user_id
            await session.flush()
    except IntegrityError as error:
        raise Conflict("slug-taken", "This address is taken", field="slug") from error
    await record(
        session,
        actor,
        "careers.page_changed",
        "organization",
        actor.organization_id,
        details={"before": before, "after": {"slug": slug, "enabled": enabled}},
    )
    return PageSettings(slug, enabled, intro, url, True)


async def find_organization(db: Database, slug: str) -> UUID:
    """The organisation whose page has this address; NotFound for one that is off or unknown."""
    wanted = slug.strip().lower()
    found: UUID | None = None
    if _SLUG.fullmatch(wanted):
        async with db.unscoped() as session:
            found = await session.scalar(
                text("SELECT organization_id FROM careers_page_organization(:slug)"),
                {"slug": wanted},
            )
    if found is None:
        raise NotFound("careers-page-not-found", "No such careers page")
    return found


async def public_page(session: AsyncSession, organization_id: UUID) -> PublicPage:
    row = await session.scalar(
        select(CareersPage).where(
            CareersPage.organization_id == organization_id, CareersPage.enabled
        )
    )
    if row is None:
        raise NotFound("careers-page-not-found", "No such careers page")
    organization = await session.get_one(Organization, organization_id)
    return PublicPage(
        organization_id=organization_id,
        slug=row.slug,
        brand=await brand(session, organization_id),
        website=organization.website,
        country=organization.country,
        timezone=organization.timezone,
        intro=row.intro,
        privacy_url=row.privacy_url,
        support_email=organization.support_email,
        future_days=(await get_policy(session, organization_id))[future_jobs.CONSENT_KIND],
    )
