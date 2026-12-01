"""Organisation branding (D5-4b SP-22; PRD §9; ADR-0060).

- **What an organisation sets:** the name candidates see (its own name by default), an accent
  colour, and a logo.
- **The accent** must carry white text at WCAG AA (4.5:1), because it is the colour of the
  buttons in emails and on candidate pages; a colour that can't is refused, not adjusted.
- **The logo** is a PNG, JPEG or WebP of at most 256 KiB, recognised from its bytes (never from
  the name or type the browser sent; SVG is refused, since it can carry script). It is kept by
  its SHA-256 and served at a public, content-addressed URL, so emails and candidate pages can
  load it; only an active organisation's current logo is ever served.
- **Changes are audited** (`branding.changed`, `branding.logo_changed`).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.models import BrandLogo, Organization, OrganizationSettings
from hirevion_core.models.branding import LOGO_MAX_BYTES
from hirevion_core.proctoring.admin import locked_settings

DEFAULT_ACCENT = "#4f46e5"
PRODUCT = "Hirevion"
NAME_MAX = 80
MIN_CONTRAST = 4.5
LOGO_PATH = "/api/v1/branding/logos/"
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")


def _channel(value: int) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def contrast_with_white(color: str) -> float:
    """The WCAG contrast ratio of white text on `color` (`#rrggbb`)."""
    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    luminance = 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)
    return 1.05 / (luminance + 0.05)


def logo_type(data: bytes) -> str | None:
    """The image type from the bytes themselves; None for anything else (SVG included)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass(frozen=True, slots=True)
class Brand:
    """What emails and candidate pages show: the name, the accent and the logo's path."""

    name: str
    accent_color: str
    logo_path: str | None

    def as_mail(self, origin: str) -> dict[str, str]:
        return {
            "name": self.name,
            "accent": self.accent_color,
            "logo_url": f"{origin.rstrip('/')}{self.logo_path}" if self.logo_path else "",
        }

    def as_payload(self) -> dict[str, str]:
        """As queued with an email; `from_payload` reads it back."""
        return {"name": self.name, "accent": self.accent_color, "logo_path": self.logo_path or ""}

    @classmethod
    def from_payload(cls, raw: object) -> Brand:
        """A queued brand, each value checked (anything malformed falls back to the default)."""
        if not isinstance(raw, dict):
            return DEFAULT_BRAND
        name, accent, logo = raw.get("name"), raw.get("accent"), raw.get("logo_path")
        good_name = isinstance(name, str) and bool(name.strip())
        good_accent = isinstance(accent, str) and bool(_HEX.match(accent))
        good_logo = (
            isinstance(logo, str)
            and logo.startswith(LOGO_PATH)
            and bool(_SHA.match(logo[len(LOGO_PATH) :]))
        )
        return cls(
            name=str(name).strip()[:NAME_MAX] if good_name else PRODUCT,
            accent_color=str(accent) if good_accent else DEFAULT_ACCENT,
            logo_path=str(logo) if good_logo else None,
        )


DEFAULT_BRAND = Brand(name=PRODUCT, accent_color=DEFAULT_ACCENT, logo_path=None)


class _Unset:
    """A field left out of a change (as opposed to None, which clears it)."""


UNSET = _Unset()


def _clean(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Only well-formed values from a stored row (anything else is ignored, not trusted)."""
    raw = raw or {}
    out: dict[str, Any] = {}
    name = raw.get("display_name")
    if isinstance(name, str) and name.strip():
        out["display_name"] = name.strip()[:NAME_MAX]
    color = raw.get("accent_color")
    if isinstance(color, str) and _HEX.match(color):
        out["accent_color"] = color.lower()
    sha = raw.get("logo_sha256")
    if isinstance(sha, str) and _SHA.match(sha):
        out["logo_sha256"] = sha
    return out


async def get_branding(session: AsyncSession, organization_id: UUID) -> dict[str, Any]:
    """The organisation's own settings: display_name, accent_color, logo_sha256 (each optional)."""
    row = await session.get(OrganizationSettings, organization_id)
    return _clean(row.branding if row is not None else None)


async def organization_name(session: AsyncSession, organization_id: UUID) -> str:
    organization = await session.get(Organization, organization_id)
    return organization.name if organization is not None else ""


async def brand(session: AsyncSession, organization_id: UUID) -> Brand:
    """The brand to show for the organisation; the product's own for the platform itself, and
    when the session's tenant can't see the organisation (or it has set nothing)."""
    if organization_id == PLATFORM_ORGANIZATION_ID:
        return DEFAULT_BRAND
    organization = await session.get(Organization, organization_id)
    if organization is None:
        return DEFAULT_BRAND
    settings = await get_branding(session, organization_id)
    sha = settings.get("logo_sha256")
    return Brand(
        name=settings.get("display_name") or organization.name,
        accent_color=settings.get("accent_color") or DEFAULT_ACCENT,
        logo_path=f"{LOGO_PATH}{sha}" if sha else None,
    )


async def set_branding(
    session: AsyncSession,
    actor: Actor,
    *,
    display_name: str | _Unset | None = UNSET,
    accent_color: str | _Unset | None = UNSET,
) -> dict[str, Any]:
    """Changes what is given: a value sets it, None (or an empty name) clears it, and what is
    left out is kept. Audited."""
    changes: dict[str, str | None] = {}
    if not isinstance(display_name, _Unset):
        name = (display_name or "").strip() or None
        if name is not None and len(name) > NAME_MAX:
            raise Invalid(
                "display-name", "Give a name of 80 characters at most", field="display_name"
            )
        changes["display_name"] = name
    if not isinstance(accent_color, _Unset):
        color = (accent_color or "").strip().lower() or None
        if color is not None:
            if not _HEX.match(color):
                raise Invalid("accent", "Give a colour like #1f6feb", field="accent_color")
            if contrast_with_white(color) < MIN_CONTRAST:
                raise Invalid(
                    "accent-contrast",
                    "That colour is too light for white text on buttons; choose a darker one",
                    field="accent_color",
                )
        changes["accent_color"] = color
    row = await locked_settings(session, actor.organization_id)
    before = _clean(row.branding)
    after = dict(before)
    for key, value in changes.items():
        if value is None:
            after.pop(key, None)
        else:
            after[key] = value
    row.branding, row.updated_by = after, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "branding.changed",
        "organization",
        actor.organization_id,
        details={"before": before, "after": after},
    )
    return after


async def set_logo(session: AsyncSession, actor: Actor, data: bytes) -> dict[str, Any]:
    """Keeps `data` as the organisation's logo (earlier logos are removed); audited."""
    if not data:
        raise Invalid("logo-empty", "Choose an image", field="logo")
    if len(data) > LOGO_MAX_BYTES:
        raise Invalid("logo-too-large", "The logo can be 256 KB at most", field="logo")
    content_type = logo_type(data)
    if content_type is None:
        raise Invalid("logo-type", "The logo must be a PNG, JPEG or WebP image", field="logo")
    sha = hashlib.sha256(data).hexdigest()
    organization_id = actor.organization_id
    row = await locked_settings(session, organization_id)
    before = _clean(row.branding)
    existing = await session.scalar(
        select(BrandLogo.id).where(
            BrandLogo.organization_id == organization_id, BrandLogo.sha256 == sha
        )
    )
    if existing is None:
        session.add(
            BrandLogo(
                organization_id=organization_id,
                sha256=sha,
                content_type=content_type,
                data=data,
                created_by=actor.user_id,
            )
        )
    await session.execute(
        delete(BrandLogo).where(
            BrandLogo.organization_id == organization_id, BrandLogo.sha256 != sha
        )
    )
    row.branding, row.updated_by = {**before, "logo_sha256": sha}, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "branding.logo_changed",
        "organization",
        organization_id,
        details={"before": before.get("logo_sha256"), "after": sha, "type": content_type},
    )
    return row.branding


async def remove_logo(session: AsyncSession, actor: Actor) -> dict[str, Any]:
    organization_id = actor.organization_id
    row = await locked_settings(session, organization_id)
    before = _clean(row.branding)
    await session.execute(delete(BrandLogo).where(BrandLogo.organization_id == organization_id))
    row.branding = {k: v for k, v in before.items() if k != "logo_sha256"}
    row.updated_by = actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "branding.logo_changed",
        "organization",
        organization_id,
        details={"before": before.get("logo_sha256"), "after": None},
    )
    return row.branding


async def public_logo(session: AsyncSession, sha: str) -> tuple[str, bytes] | None:
    """An active organisation's current logo by its hash (any tenant: a definer function)."""
    if not _SHA.match(sha):
        return None
    found = (
        await session.execute(text("SELECT content_type, data FROM brand_logo(:sha)"), {"sha": sha})
    ).first()
    return None if found is None else (str(found.content_type), bytes(found.data))
