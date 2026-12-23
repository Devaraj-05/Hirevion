"""One search over all candidates (Q40; ADR-0125).

- **`candidate_search`:** the words a candidate is found by. One row for what we know about them
  (name, email, phone, place, headline, skills) and one more for each of their resumes, so a reader
  who can't reach a job never finds somebody by a word of the resume sent for it.
- **`search_text`:** the same tidying for what is stored and what is typed: "C++", "C#" and ".NET"
  stay words, "react/redux" becomes two.
- **`candidate_search_hits`:** row-level security keeps `@@` from using the index, because the
  operator could leak rows of other organisations. This function runs as the owner and compares the
  organisation itself.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import CURRENT_ORG, grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE

revision: str = "0051"
down_revision: str | Sequence[str] | None = "0050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "candidate_search"
HITS = "candidate_search_hits(tsquery)"
REFRESH = "refresh_candidate_search(uuid)"
TEXT = "search_text(text)"

# Accents fall away; slashes, @, bars and bullets separate words.
SEARCH_TEXT_SQL = r"""
CREATE FUNCTION search_text(p_text text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog
AS $$
    SELECT translate(
        regexp_replace(
            replace(replace(replace(lower(coalesce(p_text, '')),
                'c++', 'cplusplus'), 'c#', 'csharp'), 'f#', 'fsharp'),
            '(^|[^a-z0-9])\.net', '\1dotnet', 'g'),
        'áàâäãåéèêëíìîïóòôöõúùûüñç/@|•·' || chr(92),
        'aaaaaaeeeeiiiiooooouuuunc      ')
$$
"""

# Skills are stored as the taxonomy names them and as the resume wrote them, also with their dots
# taken out and turned into spaces: "Node.js" is found as node.js, nodejs and node js. A phone
# number is stored from each of its digits on, so any four digits in a row find it.
REFRESH_SQL = """
CREATE FUNCTION refresh_candidate_search(p_candidate uuid) RETURNS void
LANGUAGE sql SET search_path = public, pg_temp
AS $$
    DELETE FROM candidate_search WHERE candidate_id = p_candidate;
    WITH known AS (
        SELECT c.id, c.organization_id,
            to_tsvector('simple', concat_ws(' ', search_text(c.name),
                search_text(c.email::text), replace(search_text(c.email::text), '.', ' '),
                (SELECT string_agg(substr(digits, n), ' ')
                 FROM regexp_replace(c.phone, '\\D', '', 'g') AS digits,
                      generate_series(1, greatest(length(digits) - 3, 0)) AS n))) AS who,
            search_text(concat_ws(' ', c.headline, c.location, (
                SELECT string_agg(concat_ws(' ', s.name, replace(s.name, '.', ''),
                    replace(s.name, '.', ' ')), ' ')
                FROM (
                    SELECT name FROM candidate_skills WHERE candidate_id = c.id
                    UNION
                    SELECT item ->> 'name' FROM jsonb_array_elements(
                        CASE jsonb_typeof(c.profile -> 'skills')
                        WHEN 'array' THEN c.profile -> 'skills' ELSE '[]' END) AS item
                ) AS s))) AS facts
        FROM candidates c WHERE c.id = p_candidate
    )
    INSERT INTO candidate_search (id, organization_id, candidate_id, document_id, who, words)
    SELECT gen_random_uuid(), k.organization_id, k.id, r.id, k.who,
        k.who || to_tsvector('simple', concat_ws(' ', k.facts, search_text(r.text)))
    FROM known k
    CROSS JOIN LATERAL (
        SELECT NULL::uuid AS id, '' AS text
        UNION ALL
        SELECT d.id, left(d.text, 200000) FROM documents d
        WHERE d.candidate_id = k.id AND d.kind = 'resume' AND d.text IS NOT NULL
    ) r
$$
"""

HITS_SQL = f"""
CREATE FUNCTION candidate_search_hits(p_query tsquery)
RETURNS TABLE (candidate_id uuid, document_id uuid, who boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT s.candidate_id, s.document_id, s.who @@ p_query
    FROM candidate_search s
    WHERE s.words @@ p_query AND s.organization_id = {CURRENT_ORG}
$$
"""  # noqa: S608  # nosec B608


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column("who", postgresql.TSVECTOR(), nullable=False),
        sa.Column("words", postgresql.TSVECTOR(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{TABLE}_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "candidate_id"],
            ["candidates.organization_id", "candidates.id"],
            name=op.f(f"fk_{TABLE}_organization_id_candidate_id_candidates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["documents.organization_id", "documents.id"],
            name=op.f(f"fk_{TABLE}_organization_id_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(f"ix_{TABLE}_words", TABLE, ["words"], postgresql_using="gin")
    op.create_index(f"ix_{TABLE}_candidate_id", TABLE, ["candidate_id"])
    op.create_index(f"ix_{TABLE}_document_id", TABLE, ["document_id"])
    op.create_index(op.f(f"ix_{TABLE}_organization_id"), TABLE, ["organization_id"])
    # The list without words, newest first.
    op.create_index(
        "ix_candidates_organization_id_updated_at",
        "candidates",
        ["organization_id", "updated_at", "id"],
    )
    op.create_index(
        "ix_candidate_skills_name", "candidate_skills", ["organization_id", sa.text("lower(name)")]
    )
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT", "DELETE"]))
    for statement in (SEARCH_TEXT_SQL, REFRESH_SQL, HITS_SQL):
        op.execute(statement)
    for function in (TEXT, REFRESH, HITS):
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {function} TO {APP_ROLE}")
    op.execute("SELECT refresh_candidate_search(id) FROM candidates")


def downgrade() -> None:
    for function in (HITS, REFRESH, TEXT):
        op.execute(f"DROP FUNCTION {function}")
    op.drop_index("ix_candidate_skills_name", table_name="candidate_skills")
    op.drop_index("ix_candidates_organization_id_updated_at", table_name="candidates")
    op.drop_table(TABLE)
