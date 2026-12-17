from __future__ import annotations

from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Integer, PrimaryKeyConstraint, Text
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin

SKILL_SOURCES = ("curated", "esco")
RELATION_KINDS = ("implies", "related", "broader")


class Skill(IdMixin, Base):
    """A skill in the shared taxonomy (ADR-0015). Every organisation reads the same list; it
    changes only by migration (or `hv taxonomy import-esco`, run as migrations are), so it carries
    no `organization_id` and the app may only read it. `source` says whether it is one of the
    curated skills (skills.yaml) or an ESCO concept (C8-36, ADR-0094); `esco_uri` is the ESCO
    concept a skill stands for, curated or not."""

    __tablename__ = "skills"
    __table_args__ = (CheckConstraint("source IN ('curated', 'esco')", name="source"),)

    name: Mapped[str] = mapped_column(CITEXT, unique=True)
    category: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, server_default="curated")
    esco_uri: Mapped[str | None] = mapped_column(Text, unique=True)
    position: Mapped[int | None] = mapped_column(Integer)
    """A curated skill's place in skills.yaml (common skills first), to order suggestions."""


class SkillAlias(Base):
    """Another way job descriptions and resumes write a skill (`js` for JavaScript). `source`
    says whether the curated files or an ESCO import gave it (C8-36)."""

    __tablename__ = "skill_aliases"
    __table_args__ = (CheckConstraint("source IN ('curated', 'esco')", name="source"),)

    alias: Mapped[str] = mapped_column(CITEXT, primary_key=True)
    skill_id: Mapped[UUID] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(Text, server_default="curated")


class SkillRelation(Base):
    """One skill implies, is related to, or is a kind of (`broader`) another (C8-36, ADR-0094).
    None of these is a match: screening records each apart and credits it weakly at most."""

    __tablename__ = "skill_relations"
    __table_args__ = (
        PrimaryKeyConstraint("skill_id", "related_id", "kind"),
        CheckConstraint("kind IN ('implies', 'related', 'broader')", name="kind"),
        CheckConstraint("source IN ('curated', 'esco')", name="source"),
        CheckConstraint("skill_id <> related_id", name="distinct"),
    )

    skill_id: Mapped[UUID] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"))
    related_id: Mapped[UUID] = mapped_column(
        ForeignKey("skills.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, server_default="curated")
