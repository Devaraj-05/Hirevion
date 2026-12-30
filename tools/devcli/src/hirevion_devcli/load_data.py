"""`hv load-data`: enough made-up data for a load test to mean something (audit Q153).

An empty database answers quickly whatever the queries are. This fills the development database
with organisations of different sizes, their jobs, candidates with a profile, screening results,
the history of each application, interviews with their evaluations and events, and the calls to the
AI. The rows are written by the database itself, from one numbered series for each organisation, so
50,000 candidates take a minute or two. The development organisation gets the largest share, because
`hv load` signs in there. Nobody in it is real, and no email address can be delivered.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.db.session import create_database
from hirevion_core.identity.bootstrap import SEED_ORGANIZATION_SLUG
from hirevion_core.settings import load_core_settings

SLUG = "load-"
MARK = "load.example.test"
LARGEST, SECOND = 0.3, 0.15
"""The share of the two largest organisations; the others have the same amount each."""
CANDIDATES_PER_JOB = 100


class LoadDataError(Exception):
    """Nothing was written."""


@dataclass(frozen=True, slots=True)
class Amounts:
    organizations: int = 20
    candidates: int = 50_000
    interviews: int = 5_000


def shares(total: int, organizations: int) -> list[int]:
    """How many of `total` each organisation gets: a large one, a middle one, many small ones."""
    if organizations == 1:
        return [total]
    if organizations == 2:
        return [total - round(total * LARGEST), round(total * LARGEST)]
    first, second = round(total * LARGEST), round(total * SECOND)
    others = organizations - 2
    each, left = divmod(total - first - second, others)
    return [first, second, *(each + (n < left) for n in range(others))]


# One numbered person after the other: `n` decides everything about them, so a run can be repeated.
# `l_people` lives until the transaction ends.
STATEMENTS: tuple[str, ...] = (
    """
    INSERT INTO jobs (id, organization_id, number, title, status, location, work_model,
        employment_type, experience_min, experience_max, description, recruiter_id, created_by,
        team_id, seniority, industry, created_at)
    SELECT gen_random_uuid(), :org, (SELECT coalesce(max(number), 0) FROM jobs
            WHERE organization_id = :org) + n,
        (ARRAY['Backend Engineer','Data Analyst','Support Lead','QA Engineer','Product Manager',
               'Payroll Specialist','Site Reliability Engineer','Sales Executive'])[1 + n % 8]
            || ' ' || n,
        (ARRAY['open','open','open','paused','closed'])[1 + n % 5],
        (ARRAY['Pune','Chennai','Bengaluru','Hyderabad'])[1 + n % 4], 'hybrid', 'full_time',
        2, 8, repeat('Owns a service from its design to its running. ', 30), :recruiter,
        :recruiter, (SELECT id FROM teams WHERE organization_id = :org LIMIT 1), 'mid', 'Software',
        now() - make_interval(days => 20 + n % 300)
    FROM generate_series(1, CAST(:jobs AS int)) AS n
    """,
    """
    INSERT INTO job_skills (organization_id, job_id, position, name, importance)
    SELECT :org, j.id, s.position, s.name, s.importance
    FROM jobs j CROSS JOIN (VALUES (0, 'Python', 'required'), (1, 'PostgreSQL', 'required'),
        (2, 'Docker', 'preferred'), (3, 'React', 'preferred')) AS s(position, name, importance)
    WHERE j.organization_id = :org AND NOT EXISTS
        (SELECT 1 FROM job_skills k WHERE k.job_id = j.id)
    """,
    """
    CREATE TEMP TABLE l_people ON COMMIT DROP AS
    WITH the_jobs AS (
        SELECT id, row_number() OVER (ORDER BY number) - 1 AS place, count(*) OVER () AS jobs
        FROM jobs WHERE organization_id = :org
    )
    SELECT n, gen_random_uuid() AS candidate, gen_random_uuid() AS application,
        gen_random_uuid() AS result, gen_random_uuid() AS interview, gen_random_uuid() AS watched,
        j.id AS job, (n * 7919 % 101)::int AS score, n <= CAST(:interviews AS int) AS interviewed,
        now() - make_interval(hours => (n::bigint * 104729 % (24 * 365))::int) AS came
    FROM generate_series(1, CAST(:candidates AS int)) AS n
    JOIN the_jobs j ON j.place = (n::bigint * 31 % 1000003) % j.jobs
    """,
    "CREATE INDEX ON l_people (n)",
    "ANALYZE l_people",
    """
    INSERT INTO candidates (id, organization_id, name, email, phone, location, headline, profile,
        created_by, created_at)
    SELECT candidate, :org,
        (ARRAY['Asha','Ravi','Meera','Karan','Divya','Imran','Lakshmi','Joseph'])[1 + n % 8]
            || ' ' || (ARRAY['Rao','Iyer','Khan','Nair','Das','Patil','Reddy'])[1 + n % 7]
            || ' ' || n,
        'person-' || n || '-' || :word || '@' || :mark, '+9190' || lpad(n::text, 8, '0'),
        (ARRAY['Pune','Chennai','Bengaluru','Hyderabad','Delhi','Kochi'])[1 + n % 6],
        'Engineer with ' || (1 + n % 14) || ' years',
        jsonb_build_object('summary', repeat('Built and ran services for payments. ', 12),
            'skills', jsonb_build_array(jsonb_build_object('name', 'Python'),
                jsonb_build_object('name', 'PostgreSQL'), jsonb_build_object('name', 'Docker')),
            'total_months', 12 * (1 + n % 14)),
        :recruiter, came
    FROM l_people
    """,
    """
    INSERT INTO applications (id, organization_id, candidate_id, job_id, stage, hiring_status,
        recruiter_id, created_by, created_at)
    SELECT application, :org, candidate, job,
        CASE WHEN interviewed THEN 'interviewed' WHEN score >= 85 THEN 'shortlisted'
             WHEN n % 20 = 0 THEN 'parsed' ELSE 'ranked' END,
        CASE WHEN interviewed THEN (ARRAY['interview_completed','additional_review','selected',
                 'rejected','interview_completed'])[1 + n % 5]
             WHEN score >= 85 THEN 'shortlisted' WHEN score < 15 THEN 'rejected'
             ELSE 'under_review' END,
        :recruiter, :recruiter, came
    FROM l_people
    """,
    """
    INSERT INTO screening_results (id, organization_id, application_id, job_id, candidate_id,
        cache_key, score, match_category, factors, strengths, concerns, scoring_version, model,
        prompt_version, created_at)
    SELECT result, :org, application, job, candidate, md5(result::text), score,
        CASE WHEN score >= 80 THEN 'strong' WHEN score >= 65 THEN 'good' WHEN score >= 45
             THEN 'partial' ELSE 'limited' END,
        jsonb_build_object('skills', score, 'experience', 100 - score),
        jsonb_build_array('Ran a payments service for three years'),
        jsonb_build_array('No evidence of leading a team'), 1, 'mock', 'load',
        came + interval '4 minutes'
    FROM l_people WHERE n % 20 <> 0
    """,
    """
    UPDATE applications a SET screening_result_id = p.result, bucket =
        CASE WHEN p.score >= 45 THEN 'eligible' WHEN p.score >= 25 THEN 'review'
             ELSE 'not_eligible' END, rank = p.place
    FROM (SELECT *, row_number() OVER (PARTITION BY job ORDER BY score DESC, n) AS place
          FROM l_people WHERE n % 20 <> 0) p
    WHERE a.id = p.application
    """,
    """
    INSERT INTO application_status_history (id, organization_id, application_id, from_status,
        to_status, source, actor_id, created_at)
    SELECT gen_random_uuid(), :org, application, 'under_review', 'shortlisted', 'user',
        :recruiter, came + interval '1 day'
    FROM l_people WHERE interviewed OR score >= 85
    """,
    """
    INSERT INTO application_history (id, organization_id, application_id, action, from_stage,
        to_stage, override, actor_id, created_at)
    SELECT gen_random_uuid(), :org, application, 'shortlist', 'ranked', 'shortlisted', score < 45,
        :recruiter, came + interval '1 day'
    FROM l_people WHERE interviewed OR score >= 85
    """,
    """
    INSERT INTO interviews (id, organization_id, number, application_id, candidate_id, job_id,
        template_id, template_version, starts_at, expires_at, duration_minutes, status,
        recruiter_id, created_by, invited_at, started_at, completed_at, ended_at, ended_reason,
        created_at)
    SELECT interview, :org, (SELECT coalesce(max(number), 0) FROM interviews
            WHERE organization_id = :org) + n,
        application, candidate, job, :template, 1, came + interval '3 days',
        came + interval '10 days', 45, 'evaluated', :recruiter, :recruiter,
        came + interval '1 day', came + interval '3 days',
        came + interval '3 days 40 minutes', came + interval '3 days 40 minutes', 'finished',
        came + interval '1 day'
    FROM l_people WHERE interviewed
    """,
    """
    INSERT INTO interview_questions (id, organization_id, interview_id, position, kind, stage,
        text, skill, source, asked_at, status, closed_at)
    SELECT gen_random_uuid(), :org, interview, q, 'main', 'technical',
        'Tell me how you would find a slow query.',
        (ARRAY['Python','PostgreSQL','Docker','React'])[1 + q % 4], 'generated',
        came + interval '3 days' + make_interval(mins => q * 4), 'answered',
        came + interval '3 days' + make_interval(mins => q * 4 + 3)
    FROM l_people CROSS JOIN generate_series(1, 9) AS q WHERE interviewed
    """,
    """
    INSERT INTO evaluations (id, organization_id, interview_id, sequence, prompt_version,
        rubric_version, evaluation_version, status, overall_score, communication_score, skills,
        summary, completed_at, created_at)
    SELECT gen_random_uuid(), :org, interview, 1, 'load', 'load', 'load', 'ready',
        round((score / 10.0)::numeric, 1), 7,
        jsonb_build_array(
            jsonb_build_object('skill', 'Python', 'score', round((score / 10.0)::numeric, 1)),
            jsonb_build_object('skill', 'PostgreSQL', 'score', 6)),
        jsonb_build_object('coding', jsonb_build_object('status', 'reviewed', 'score', 6)),
        came + interval '3 days 50 minutes', came + interval '3 days 41 minutes'
    FROM l_people WHERE interviewed
    """,
    """
    INSERT INTO proctor_sessions (id, organization_id, interview_id, level, policy_version,
        status, opened_at, closed_at)
    SELECT watched, :org, interview, 'standard', 1, 'closed', came + interval '3 days',
        came + interval '3 days 40 minutes'
    FROM l_people WHERE interviewed
    """,
    """
    INSERT INTO proctor_events (id, organization_id, proctor_session_id, interview_id, origin,
        event, source, started_at, duration_ms, ongoing, severity, policy_version, received_at)
    SELECT gen_random_uuid(), :org, watched, interview, 'server',
        (ARRAY['FACE_ABSENT','LOOKING_AWAY','PHONE_DETECTED','WINDOW_FOCUS_LOST'])[1 + e % 4],
        'camera', came + interval '3 days' + make_interval(mins => e * 3), 4000, false,
        (ARRAY['INFO','WARNING','CRITICAL'])[1 + e % 3], 1,
        came + interval '3 days' + make_interval(mins => e * 3, secs => 2)
    FROM l_people CROSS JOIN generate_series(1, 10) AS e WHERE interviewed
    """,
    """
    INSERT INTO ai_invocations (id, organization_id, occurred_at, service, purpose, provider,
        model, latency_ms, status, input_tokens, output_tokens, cost_usd, cost_basis, input_refs)
    SELECT gen_random_uuid(), :org, came + make_interval(mins => c), 'llm',
        (ARRAY['resume.extract','screening.match','interview.analyze'])[c], 'mock', 'mock',
        400 + (n * 37 % 900), CASE WHEN n % 200 = 0 THEN 'error' ELSE 'ok' END, 2500, 400,
        0.002, 'list', jsonb_build_object('application_id', application)
    FROM l_people CROSS JOIN generate_series(1, 3) AS c
    """,
)


async def _organization(session: AsyncSession, number: int) -> tuple[UUID, str]:
    """The development organisation first, then `Load company 02`, `03` and so on."""
    if number == 1:
        found = await session.scalar(
            text("SELECT id FROM organizations WHERE slug = :slug"),
            {"slug": SEED_ORGANIZATION_SLUG},
        )
        if found is None:
            raise LoadDataError("Run `hv seed-identity` first: the load test signs in there.")
        return UUID(str(found)), "one"
    slug = f"{SLUG}{number:02}"
    made = await session.scalar(
        text(
            "INSERT INTO organizations (id, name, slug) VALUES (gen_random_uuid(), :name, :slug) "
            "RETURNING id"
        ),
        {"name": f"Load company {number:02}", "slug": slug},
    )
    return UUID(str(made)), slug


async def _people(session: AsyncSession, org: UUID, word: str) -> dict[str, Any]:
    """A recruiter who owns the jobs, and the interview template; both are made when missing."""
    recruiter = await session.scalar(
        text(
            "SELECT id FROM users WHERE organization_id = :org ORDER BY (email LIKE 'recruiter@%')"
            " DESC, created_at LIMIT 1"
        ),
        {"org": org},
    )
    if recruiter is None:
        recruiter = await session.scalar(
            text(
                "INSERT INTO users (id, organization_id, email, name, status) VALUES "
                "(gen_random_uuid(), :org, :email, 'Load Recruiter', 'active') RETURNING id"
            ),
            {"org": org, "email": f"recruiter-{word}@{MARK}"},
        )
    template = await session.scalar(
        text(
            "INSERT INTO interview_templates (id, organization_id, name, created_by) VALUES "
            "(gen_random_uuid(), :org, 'Load interview', :recruiter) RETURNING id"
        ),
        {"org": org, "recruiter": recruiter},
    )
    await session.execute(
        text(
            "INSERT INTO interview_template_versions (organization_id, template_id, version, name,"
            " duration_minutes, question_count, created_by) VALUES "
            "(:org, :template, 1, 'Load interview', 45, 9, :recruiter)"
        ),
        {"org": org, "template": template, "recruiter": recruiter},
    )
    return {"recruiter": recruiter, "template": template}


async def _counts(session: AsyncSession) -> dict[str, int]:
    tables = (
        *("organizations", "jobs", "candidates", "applications", "interviews"),
        *("proctor_events", "ai_invocations"),
    )
    return {
        # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
        table: int(await session.scalar(text(f"SELECT count(*) FROM {table}")) or 0)  # noqa: S608  # nosec B608
        for table in tables
    }


async def fill(
    session: AsyncSession, number: int, candidates: int, interviews: int
) -> tuple[str, UUID]:
    """One organisation's data, in the caller's transaction."""
    org, word = await _organization(session, number)
    await session.execute(text("SELECT set_config('app.org_id', :org, true)"), {"org": str(org)})
    values = {
        "org": org,
        "word": word,
        "mark": MARK,
        "jobs": max(3, candidates // CANDIDATES_PER_JOB),
        "candidates": candidates,
        "interviews": interviews,
        **(await _people(session, org, word)),
    }
    for statement in STATEMENTS:
        asked = {name: value for name, value in values.items() if f":{name}" in statement}
        await session.execute(text(statement), asked)
    return word, org


async def load_data(
    amounts: Amounts, environment: str, say: Callable[[str], None] = print
) -> Mapping[str, int]:
    """Writes the data, one transaction for each organisation, and returns how much there is now.
    It refuses in production, and when it has already run."""
    if environment == "production":
        raise LoadDataError("Made-up data has no place in production.")
    if amounts.interviews > amounts.candidates:
        raise LoadDataError("There can't be more interviews than candidates.")
    admin = create_database(load_core_settings(), "admin")
    try:
        async with admin.unscoped() as session:
            if await session.scalar(
                text("SELECT 1 FROM candidates WHERE email LIKE '%@' || :mark LIMIT 1"),
                {"mark": MARK},
            ):
                raise LoadDataError("The data is already there; `hv reset` starts from nothing.")
        people = shares(amounts.candidates, amounts.organizations)
        interviews = shares(amounts.interviews, amounts.organizations)
        for number, (candidates, held) in enumerate(zip(people, interviews, strict=True), start=1):
            async with admin.unscoped() as session:
                word, _ = await fill(session, number, candidates, held)
            say(f"{word}: {candidates} candidates, {held} interviews")
        async with admin.unscoped() as session:
            await session.execute(text("ANALYZE"))
            return await _counts(session)
    finally:
        await admin.dispose()
