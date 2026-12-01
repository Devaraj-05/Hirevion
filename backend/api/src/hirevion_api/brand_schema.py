"""The organisation's brand as candidate surfaces receive it (D5-4b; ADR-0060)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from hirevion_core.branding import Brand


class CandidateBrand(BaseModel):
    name: str = Field(description="The name candidates see.")
    accent_color: str = Field(description="`#rrggbb`; white text on it reaches 4.5:1.")
    logo_url: str | None = Field(
        description="The logo's path on the API (`/api/v1/branding/logos/{sha256}`); none if unset."
    )


def candidate_brand(look: Brand) -> CandidateBrand:
    return CandidateBrand(name=look.name, accent_color=look.accent_color, logo_url=look.logo_path)
