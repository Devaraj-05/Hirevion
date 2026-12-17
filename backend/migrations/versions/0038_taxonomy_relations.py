"""The taxonomy, grown (C8-36; ADR-0094).

- `skills` gains `source` (`curated`, from skills.yaml, or `esco`, from `hv taxonomy import-esco`)
  and `esco_uri`, the ESCO concept a skill stands for.
- `skill_relations`: one skill implies, is related to, or is a kind of (`broader`) another. Shared
  by every organisation, like the skills; the app may only read it.
- The curated skills, aliases and relations are synced from `skills.yaml` and
  `skill_relations.yaml`: new skills added, aliases moved where the files moved them (`spring` is
  now the Spring Framework, not Spring Boot), curated relations replaced.

Downgrade drops the new column and table; the skills and aliases the sync added stay, as data a
later sync would add again.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from hirevion_core.db.rls import grant_sql
from hirevion_core.ids import uuid7
from hirevion_core.jobs.taxonomy_data import curated_relations, curated_skills, fold

revision: str = "0038"
down_revision: str | Sequence[str] | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCES = ("curated", "esco")
KINDS = ("implies", "related", "broader")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _sync_curated() -> None:
    """The database's curated skills, aliases and relations, as the files have them."""
    bind = op.get_bind()
    skills = curated_skills()
    for position, skill in enumerate(skills):
        bind.execute(
            sa.text(
                "INSERT INTO skills (id, name, category, source, position) VALUES (:id, :name, "
                ":category, 'curated', :position) ON CONFLICT (name) DO UPDATE SET category = "
                "EXCLUDED.category, source = 'curated', position = EXCLUDED.position"
            ),
            {
                "id": uuid7(),
                "name": skill.name,
                "category": skill.category,
                "position": position,
            },
        )
    ids = {
        fold(name): skill_id
        for skill_id, name in bind.execute(
            sa.text("SELECT id, name FROM skills WHERE source = 'curated'")
        )
    }
    bind.execute(sa.text("DELETE FROM skill_aliases WHERE source = 'curated'"))
    for skill in skills:
        for alias in skill.aliases:
            bind.execute(
                sa.text(
                    "INSERT INTO skill_aliases (alias, skill_id, source) VALUES (:alias, "
                    ":skill_id, 'curated') ON CONFLICT (alias) DO UPDATE SET skill_id = "
                    "EXCLUDED.skill_id, source = 'curated'"
                ),
                {"alias": alias, "skill_id": ids[fold(skill.name)]},
            )
    bind.execute(sa.text("DELETE FROM skill_relations WHERE source = 'curated'"))
    for relation in curated_relations():
        bind.execute(
            sa.text(
                "INSERT INTO skill_relations (skill_id, related_id, kind, source) "
                "VALUES (:skill_id, :related_id, :kind, 'curated') ON CONFLICT DO NOTHING"
            ),
            {
                "skill_id": ids[fold(relation.source)],
                "related_id": ids[fold(relation.target)],
                "kind": relation.kind,
            },
        )


def upgrade() -> None:
    op.add_column(
        "skills", sa.Column("source", sa.Text(), server_default="curated", nullable=False)
    )
    op.add_column("skills", sa.Column("esco_uri", sa.Text(), nullable=True))
    # A curated skill's place in skills.yaml, common skills first: it orders suggestions.
    op.add_column("skills", sa.Column("position", sa.Integer(), nullable=True))
    op.create_check_constraint(op.f("ck_skills_source"), "skills", _in("source", SOURCES))
    op.create_unique_constraint(op.f("uq_skills_esco_uri"), "skills", ["esco_uri"])
    # An ESCO spelling of a curated skill is kept apart, so the files' sync never drops it.
    op.add_column(
        "skill_aliases",
        sa.Column("source", sa.Text(), server_default="curated", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_skill_aliases_source"), "skill_aliases", _in("source", SOURCES)
    )

    op.create_table(
        "skill_relations",
        sa.Column("skill_id", sa.Uuid(), nullable=False),
        sa.Column("related_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), server_default="curated", nullable=False),
        sa.CheckConstraint(_in("kind", KINDS), name=op.f("ck_skill_relations_kind")),
        sa.CheckConstraint(_in("source", SOURCES), name=op.f("ck_skill_relations_source")),
        sa.CheckConstraint("skill_id <> related_id", name=op.f("ck_skill_relations_distinct")),
        sa.ForeignKeyConstraint(
            ["skill_id"],
            ["skills.id"],
            name=op.f("fk_skill_relations_skill_id_skills"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["related_id"],
            ["skills.id"],
            name=op.f("fk_skill_relations_related_id_skills"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("skill_id", "related_id", "kind", name=op.f("pk_skill_relations")),
    )
    op.create_index(op.f("ix_skill_relations_related_id"), "skill_relations", ["related_id"])
    op.execute(grant_sql("skill_relations", ["SELECT"]))
    _sync_curated()


def downgrade() -> None:
    op.drop_index(op.f("ix_skill_relations_related_id"), table_name="skill_relations")
    op.drop_table("skill_relations")
    op.drop_constraint(op.f("ck_skill_aliases_source"), "skill_aliases", type_="check")
    op.drop_column("skill_aliases", "source")
    op.drop_constraint(op.f("uq_skills_esco_uri"), "skills", type_="unique")
    op.drop_constraint(op.f("ck_skills_source"), "skills", type_="check")
    op.drop_column("skills", "position")
    op.drop_column("skills", "esco_uri")
    op.drop_column("skills", "source")
