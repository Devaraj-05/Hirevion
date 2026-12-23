"""A resume in another language is also found by its English (C9, audit Q105; ADR-0136).

`refresh_candidate_search` reads the English of what the resume says (`extraction ->> 'english'`)
beside the resume's own text, so "payments" finds a resume in Hindi too. Nothing stored so far has
that English, so nothing is indexed again.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0058"
down_revision: str | Sequence[str] | None = "0057"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWN = "left(d.text, 200000)"
BOTH = f"concat_ws(' ', {OWN}, left(d.extraction ->> 'english', 100000))"

# As in 0051, but for what is read of a resume.
REFRESH_SQL = """
CREATE OR REPLACE FUNCTION refresh_candidate_search(p_candidate uuid) RETURNS void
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
        SELECT d.id, __RESUME__ FROM documents d
        WHERE d.candidate_id = k.id AND d.kind = 'resume' AND d.text IS NOT NULL
    ) r
$$
"""


def upgrade() -> None:
    op.execute(REFRESH_SQL.replace("__RESUME__", BOTH))


def downgrade() -> None:
    op.execute(REFRESH_SQL.replace("__RESUME__", OWN))
