"""Every stored vector names the model that made it (C9, audit Q100; ADR-0134).

The whole-document vectors of resumes, candidates and jobs get their model from the record of the
AI call that made them. Where that can't be told for certain (no record is left, or two models
were asked), the model is written down as `unknown`: such a vector is compared with nothing, and
the background rebuild makes it again.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, identifier, tenant_policy_sql
from hirevion_core.settings import APP_ROLE

revision: str = "0057"
down_revision: str | Sequence[str] | None = "0056"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("documents", "candidates", "jobs")
REBUILDS = "embedding_rebuilds"
REMADE = "semantic_similarity, similarity_model, versions"
NAMED = (
    "(embedding IS NULL) = (embedding_model IS NULL) "
    "AND (embedding IS NULL) = (embedding_dimensions IS NULL) "
    "AND (embedding IS NULL OR "
    "(embedding_model <> '' AND embedding_dimensions = vector_dims(embedding)))"
)

# Which model answered for each document or job, when only one ever did.
MADE_SQL = """
CREATE TEMPORARY TABLE vector_made AS
SELECT organization_id, purpose, input_refs->>'ref' AS ref, min(model) AS model,
       count(DISTINCT model) AS models
FROM ai_invocations
WHERE service = 'embedding' AND status = 'ok'
  AND purpose IN ('resume.embed', 'jd.embed', 'job.embed') AND input_refs ? 'ref'
GROUP BY 1, 2, 3
"""

FILL_SQL = (
    """
UPDATE documents d SET embedding_model = m.model
FROM vector_made m
WHERE d.embedding IS NOT NULL AND m.purpose = 'resume.embed' AND m.models = 1
  AND m.organization_id = d.organization_id AND m.ref = d.id::text
""",
    # A copy of a resume already read took that one's vector.
    """
UPDATE documents d SET embedding_model = o.embedding_model
FROM documents o
WHERE d.embedding IS NOT NULL AND d.embedding_model IS NULL
  AND o.organization_id = d.organization_id AND o.id::text = d.flags->>'duplicate_of'
  AND o.embedding_model IS NOT NULL AND o.embedding = d.embedding
""",
    """
UPDATE candidates c SET embedding_model = d.embedding_model
FROM documents d
WHERE c.embedding IS NOT NULL AND d.organization_id = c.organization_id
  AND d.id = c.resume_document_id AND d.embedding_model IS NOT NULL
  AND d.embedding = c.embedding
""",
    """
UPDATE jobs j SET embedding_model = m.model
FROM vector_made m
WHERE j.embedding IS NOT NULL AND m.purpose = 'job.embed' AND m.models = 1
  AND m.organization_id = j.organization_id AND m.ref = j.id::text
""",
    # A job never edited since its description was read keeps the description's vector.
    """
UPDATE jobs j SET embedding_model = m.model
FROM vector_made m
WHERE j.embedding IS NOT NULL AND j.embedding_model IS NULL
  AND m.purpose = 'jd.embed' AND m.models = 1
  AND m.organization_id = j.organization_id AND m.ref = j.jd_document_id::text
  AND NOT EXISTS (
      SELECT 1 FROM vector_made own
      WHERE own.purpose = 'job.embed' AND own.organization_id = j.organization_id
        AND own.ref = j.id::text
  )
""",
)

ONE_MODEL_SQL = """
CREATE FUNCTION passages_of_one_model() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_temp
AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM document_passages p
        WHERE p.organization_id = NEW.organization_id
          AND p.document_id IS NOT DISTINCT FROM NEW.document_id
          AND p.job_id IS NOT DISTINCT FROM NEW.job_id
          AND p.job_version IS NOT DISTINCT FROM NEW.job_version
          AND (p.model, p.dimensions) <> (NEW.model, NEW.dimensions)
          AND EXISTS (SELECT 1 FROM document_passages mine
                      WHERE mine.id = NEW.id AND mine.model = NEW.model)
    ) THEN
        RAISE EXCEPTION 'passages of one owner come from two embedding models'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'passages_of_one_model';
    END IF;
    RETURN NULL;
END
$$
"""


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("embedding_model", sa.Text(), nullable=True))
        op.add_column(table, sa.Column("embedding_dimensions", sa.Integer(), nullable=True))
    op.execute(MADE_SQL)
    for statement in FILL_SQL:
        op.execute(statement)
    op.execute("DROP TABLE vector_made")
    for table in TABLES:
        op.execute(
            f"UPDATE {table} SET embedding_model = COALESCE(embedding_model, 'unknown'), "  # noqa: S608  # nosec B608 - fixed table names
            "embedding_dimensions = vector_dims(embedding) WHERE embedding IS NOT NULL"
        )
        op.create_check_constraint(op.f(f"ck_{table}_embedding_model"), table, NAMED)

    # Passages have named their model from the start; now their length too, and one model each.
    # Any owner with two models loses its passages: matching makes them again when it needs them.
    op.execute(
        """
        DELETE FROM document_passages p USING (
            SELECT organization_id, document_id, job_id, job_version FROM document_passages
            GROUP BY 1, 2, 3, 4 HAVING count(DISTINCT model) > 1
        ) mixed
        WHERE p.organization_id = mixed.organization_id
          AND p.document_id IS NOT DISTINCT FROM mixed.document_id
          AND p.job_id IS NOT DISTINCT FROM mixed.job_id
          AND p.job_version IS NOT DISTINCT FROM mixed.job_version
        """
    )
    op.add_column("document_passages", sa.Column("dimensions", sa.Integer(), nullable=True))
    op.execute("UPDATE document_passages SET dimensions = vector_dims(embedding)")
    op.alter_column("document_passages", "dimensions", nullable=False)
    op.create_check_constraint(
        op.f("ck_document_passages_embedding_model"),
        "document_passages",
        "model NOT IN ('', 'unknown') AND dimensions = vector_dims(embedding)",
    )
    op.execute(ONE_MODEL_SQL)
    op.execute(
        "CREATE CONSTRAINT TRIGGER passages_of_one_model "
        "AFTER INSERT OR UPDATE OF model, dimensions, document_id, job_id, job_version "
        "ON document_passages DEFERRABLE INITIALLY DEFERRED "
        "FOR EACH ROW EXECUTE FUNCTION passages_of_one_model()"
    )

    # Nothing says for certain which model an earlier similarity came from: the rebuild works it
    # out again from the two vectors, which needs no AI call when they are of today's model.
    op.add_column("screening_results", sa.Column("similarity_model", sa.Text(), nullable=True))
    op.execute(
        "UPDATE screening_results SET similarity_model = 'unknown' "
        "WHERE semantic_similarity IS NOT NULL"
    )
    op.create_check_constraint(
        op.f("ck_screening_results_similarity_model"),
        "screening_results",
        "(semantic_similarity IS NULL) = (similarity_model IS NULL)",
    )
    # A result stays as it was made, but for its eligibility (0039) and now this figure.
    op.execute(f"GRANT UPDATE ({REMADE}) ON screening_results TO {identifier(APP_ROLE)}")

    op.create_table(
        REBUILDS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), server_default="running", nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("total", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("done", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "failed",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("input_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("cost_usd", sa.Numeric(14, 6), server_default=sa.text("0"), nullable=False),
        sa.Column("estimated_usd", sa.Numeric(14, 6), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("leased_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('running', 'waiting', 'done')", name=op.f(f"ck_{REBUILDS}_status")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{REBUILDS}_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{REBUILDS}")),
        sa.UniqueConstraint(
            "organization_id",
            "model",
            "dimensions",
            name=op.f(f"uq_{REBUILDS}_organization_id_model_dimensions"),
        ),
    )
    op.create_index(op.f(f"ix_{REBUILDS}_organization_id"), REBUILDS, ["organization_id"])
    for statement in tenant_policy_sql(REBUILDS):
        op.execute(statement)
    op.execute(grant_sql(REBUILDS, ["SELECT", "INSERT", "UPDATE"]))


def downgrade() -> None:
    op.execute(
        "REVOKE UPDATE (semantic_similarity, versions) ON screening_results "
        f"FROM {identifier(APP_ROLE)}"
    )
    op.drop_table(REBUILDS)
    op.drop_constraint(
        op.f("ck_screening_results_similarity_model"), "screening_results", type_="check"
    )
    op.drop_column("screening_results", "similarity_model")
    op.execute("DROP TRIGGER passages_of_one_model ON document_passages")
    op.execute("DROP FUNCTION passages_of_one_model()")
    op.drop_constraint(
        op.f("ck_document_passages_embedding_model"), "document_passages", type_="check"
    )
    op.drop_column("document_passages", "dimensions")
    for table in TABLES:
        op.drop_constraint(op.f(f"ck_{table}_embedding_model"), table, type_="check")
        op.drop_column(table, "embedding_dimensions")
        op.drop_column(table, "embedding_model")
