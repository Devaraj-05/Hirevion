"""`hv score-results` (audit Q32, ADR-0133): each organisation's resume scores beside what happened
later, as text. The figures are those of the analytics page, over everything; totals only, no
names. It reads and changes nothing."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select

from hirevion_core.access.scope import ResourceScope
from hirevion_core.analytics.catalogue import SCORE_RESULTS, SCORE_VALIDITY
from hirevion_core.analytics.validity import Comparison, Validity, score_validity
from hirevion_core.dashboard import DashboardFilters
from hirevion_core.db.session import create_database
from hirevion_core.models import Job, Organization
from hirevion_core.settings import load_core_settings

from .interview_eval import NotUsable

NOBODY = UUID(int=0)
TITLES = {
    "interview": "The interview's score",
    "people": "What interviewers recommended",
    "decision": "The decision after the interview",
    "work": "How the job went",
}
VERDICTS = {
    "goes_along": "**Higher resume scores went with better results.**",
    "no_link": "**No link was found at this number of people.** That isn't proof of none.",
    "opposite": "**Higher resume scores went with worse results.** Look into the criteria.",
}
CAUTIONS = {
    "who_is_known": "Not everybody ranked has this result, and those who have it had higher "
    "scores to begin with. A real link looks weaker inside such a group.",
    "saw_the_score": "The people who judged could see the score, so the two agree more than they "
    "would by themselves.",
    "both_by_ai": "Both scores come from an AI and may share a mistake.",
    "several_versions": "The scores were made with different settings, prompts or models.",
}


async def gather(organization: str | None, job: int | None = None) -> dict[str, Validity]:
    """By organisation (its slug)."""
    core = load_core_settings()
    admin, db = create_database(core, "admin"), create_database(core, "app")
    found: dict[str, Validity] = {}
    try:
        async with admin.unscoped() as session:
            statement = select(Organization.id, Organization.slug).order_by(Organization.slug)
            if organization is not None:
                statement = statement.where(Organization.slug == organization)
            organizations = [(row.id, row.slug) for row in await session.execute(statement)]
        if organization is not None and not organizations:
            raise NotUsable(f"There is no organisation {organization}")
        everything = ResourceScope(NOBODY, organization_wide=True, team_ids=frozenset())
        for organization_id, slug in organizations:
            async with db.tenant(organization_id) as session:
                filters = DashboardFilters()
                if job is not None:
                    job_id = await session.scalar(select(Job.id).where(Job.number == job))
                    if job_id is None:
                        continue
                    filters = DashboardFilters(job_id=job_id)
                found[slug] = await score_validity(session, everything, filters, candidates=True)
    finally:
        await db.dispose()
        await admin.dispose()
    if job is not None and not found:
        raise NotUsable(f"There is no job {job}")
    return found


def _share(hits: int, low: float | None, high: float | None, known: int) -> str:
    text = f"{hits} of {known}"
    if low is None or high is None or not known:
        return text
    return f"{text} ({low:.0%} to {high:.0%})"


def _part(one: Comparison, least: dict[str, int]) -> list[str]:
    found = one.correlation
    if found is None:
        verdict = (
            f"**Too few to say: {one.people} people.** It takes {least['people']}, and "
            f"{least['each']} each with a good and a poor result where the result is one or the "
            "other."
        )
    else:
        verdict = (
            f"{VERDICTS[one.verdict]} Rank correlation {found.value:.2f} (95% between "
            f"{found.low:.2f} and {found.high:.2f}), {found.people} people in {found.groups} "
            f"{'job' if found.groups == 1 else 'jobs'}."
        )
    average = one.kind == "interview"
    lines = [
        f"## {TITLES[one.kind]}",
        "",
        dict(SCORE_RESULTS)[one.kind],
        "",
        verdict,
        "",
        f"| Match | Ranked | With this result | {'Average' if average else 'Went well'} |",
        "|---|---|---|---|",
        *(
            f"| {band.category} | {band.screened} | {band.known} | "
            + (
                ("" if band.average is None else f"{band.average:.1f}")
                if average
                else _share(band.hits or 0, band.low, band.high, band.known)
            )
            + " |"
            for band in one.bands
        ),
        "",
    ]
    if one.score_known is not None and one.score_unknown is not None:
        lines += [
            f"Average resume score: {one.score_known:.0f} with this result, "
            f"{one.score_unknown:.0f} without.",
            "",
        ]
    if one.left_out:
        lines += [f"Left out: {one.left_out} turned away without an interview.", ""]
    if one.cautions:
        lines += [*(f"- {CAUTIONS[caution]}" for caution in one.cautions), ""]
    return lines


def markdown(slug: str, result: Validity) -> str:
    lines = [
        f"# Resume scores and what happened later: {slug}",
        "",
        f"{result.screened} ranked applications. {SCORE_VALIDITY}",
        "",
        "Nothing was changed. If you change weights because of this, change them for new jobs, "
        "and look again with new people.",
        "",
    ]
    for one in result.comparisons:
        lines += _part(one, result.minimum)
    return "\n".join(lines)


__all__ = ["gather", "markdown"]
