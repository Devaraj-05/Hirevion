"""Scoring v2 (C8-39, ADR-0097): the match score built from the matching record (C8-38) and the
eligibility (C8-37), deterministically. The AI never sets a score: it only supplies checked
verdicts, which count by the evidence they cite.

- **A skill's credit** (0 to 1) starts from its evidence level: at work 1.0, in an internship
  0.85, in a project 0.7, only mentioned 0.35. It is capped when the evidence falls below the
  skill's minimum, scaled by the share of its years (never under half), and x 0.8 when last used
  more than five years ago. A related skill counts at most 0.3, an implied one 0.25, and a
  partial verdict 0.5. The credits are the configuration's (scheme 2).
- **Six categories** (0 to 1):
  - must-have: the weighted mean of the required skills;
  - preferred: their weighted mean x the must-have score, so they never make up for must-haves;
  - experience: relevant months against the minimum (a year when none is set), blended 80/20
    with the title's similarity, x 0.9 when the seniority is below the job's;
  - responsibilities: the responsibilities and the domain, 1 for a match, 0.5 for a partial;
  - projects: the projects verdict, professional projects counting more; with no projects, the
    responsibilities stand in;
  - education: the eligibility check's education items.
- **A category with nothing to judge** is left out and the others' weights scale up, so scores
  stay comparable with the thresholds.
- **The score** is 100 x Σ weight x score / Σ weight. Every category keeps its score, weight and
  contribution (points).
- **The match category:** strong, good, partial or limited by the thresholds; `review` when the
  resume couldn't be read, or when too few criteria could be judged."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from hirevion_core.screening.config import CATEGORIES, Config

SCORING_VERSION = 2
STALE_MONTHS = 60
TITLE_FLOOR = 0.2
TITLE_CEILING = 0.8
_HALF = {"match": 1.0, "partial": 0.5}
_PROJECT_CONTEXT = {"professional": 1.0, "academic": 0.85, "personal": 0.85}
_ELIGIBILITY_CREDIT = {"pass": 1.0, "needs_review": 0.5}


def _month(label: str) -> int:
    year, month = label.split("-")
    return int(year) * 12 + int(month) - 1


def _now(matching: Mapping[str, Any]) -> int | None:
    try:
        as_of = date.fromisoformat(str(matching.get("as_of")))
    except ValueError:
        return None
    return as_of.year * 12 + as_of.month - 1


def credit(record: Mapping[str, Any], credits: Mapping[str, float], *, now: int | None) -> float:
    """What a skill's evidence is worth, from 0 to 1."""
    status = record.get("status")
    if status not in ("match", "partial"):
        return 0.0
    verdict = record.get("verdict") or {}
    if record.get("source") == "llm":
        value = credits.get(str(verdict.get("level") or record.get("level")), credits["mentioned"])
        if status == "partial":
            value = min(value, credits["partial"])
    elif record.get("match") == "related":
        cap = credits["implies"] if record.get("relation") == "implies" else credits["related"]
        value = min(credits.get(str(record.get("level")), credits["mentioned"]), cap)
    else:
        value = credits.get(str(record.get("level")), credits["mentioned"])
        if not record.get("meets_evidence"):
            value = min(value, credits["below_minimum"])
        minimum = record.get("min_years")
        if not record.get("meets_years") and minimum:
            value *= max(0.5, int(record.get("months") or 0) / (float(minimum) * 12))
    last = record.get("last_used")
    if now is not None and last and now - _month(str(last)) > STALE_MONTHS:
        value *= credits["stale"]
    return round(value, 4)


def _assessable(record: Mapping[str, Any]) -> bool:
    """A soft skill nobody could judge is left out rather than counted as missing."""
    return not (record.get("kind") == "soft" and record.get("status") == "unknown")


def _weighted(records: Sequence[Mapping[str, Any]], credits: Mapping[str, float]) -> float | None:
    if not records:
        return None
    total = sum(int(record.get("weight") or 1) for record in records)
    return (
        sum(int(record.get("weight") or 1) * credits[str(record["key"])] for record in records)
        / total
    )


def _experience(experience: Mapping[str, Any] | None, experience_min: float | None) -> float:
    if not experience:
        return 0.0
    target = experience_min * 12 if experience_min else 12
    months = min(1.0, int(experience.get("relevant_months") or 0) / target)
    similarity = experience.get("best_title_similarity")
    title = (
        0.0
        if similarity is None
        else min(1.0, max(0.0, (float(similarity) - TITLE_FLOOR) / (TITLE_CEILING - TITLE_FLOOR)))
    )
    value = 0.8 * months + 0.2 * title
    if (experience.get("seniority") or {}).get("alignment") == "below":
        value *= 0.9
    return value


def _projects(criteria: Sequence[Mapping[str, Any]], contexts: Mapping[int, str]) -> float | None:
    found = next((item for item in criteria if item.get("kind") == "projects"), None)
    if found is None:
        return None
    base = _HALF.get(str(found.get("status")), 0.0)
    cited = [
        _PROJECT_CONTEXT.get(contexts.get(int(item["ordinal"]), ""), 0.9)
        for item in found.get("evidence") or []
        if item.get("kind") == "project"
    ]
    return base * (max(cited) if cited else 0.9)


def score(
    matching: Mapping[str, Any],
    eligibility: Mapping[str, Any] | None,
    *,
    experience_min: float | None,
    settings: Config,
    project_contexts: Mapping[int, str] | None = None,
) -> dict[str, Any]:
    """The score of one application, with everything it was made of."""
    credits_by_skill = {
        str(record["key"]): credit(record, settings.credits, now=_now(matching))
        for record in matching.get("skills") or []
    }
    skills = [r for r in matching.get("skills") or [] if _assessable(r)]
    required = [r for r in skills if r.get("importance") == "required"]
    preferred = [r for r in skills if r.get("importance") != "required"]
    criteria = list(matching.get("criteria") or [])
    duties = [item for item in criteria if item.get("kind") in ("responsibility", "domain")]
    unread = any(w.get("reason") == "resume-unread" for w in matching.get("warnings") or [])

    must_have = _weighted(required, credits_by_skill)
    wanted = _weighted(preferred, credits_by_skill)
    responsibilities = (
        sum(_HALF.get(str(item.get("status")), 0.0) for item in duties) / len(duties)
        if duties
        else None
    )
    projects = _projects(criteria, project_contexts or {})
    education_items = [
        item for item in (eligibility or {}).get("items") or [] if item.get("kind") == "education"
    ]
    values: dict[str, float | None] = {
        "must_have": must_have,
        "experience": _experience(matching.get("experience"), experience_min),
        "responsibilities": responsibilities,
        "projects": projects if projects is not None else responsibilities,
        "education": sum(
            _ELIGIBILITY_CREDIT.get(str(item.get("status")), 0.0) for item in education_items
        )
        / len(education_items)
        if education_items
        else None,
        "preferred": None if wanted is None else wanted * (1.0 if must_have is None else must_have),
    }
    applicable = {name: value for name, value in values.items() if value is not None}
    weight_total = sum(settings.weights.get(name, 0) for name in applicable)
    categories: dict[str, dict[str, Any]] = {}
    for name in CATEGORIES:
        value, weight = values.get(name), settings.weights.get(name, 0)
        contribution = (
            100 * weight * value / weight_total if value is not None and weight_total else 0.0
        )
        categories[name] = {
            "score": None if value is None else round(value, 4),
            "weight": weight,
            "contribution": round(contribution, 2),
            "applicable": value is not None,
        }
    total = round(sum(c["contribution"] for c in categories.values()))

    judged_items = [*required, *duties, *(c for c in criteria if c.get("kind") == "projects")]
    judged = [
        item for item in judged_items if item.get("status") in ("match", "partial", "no_match")
    ]
    coverage = round(len(judged) / len(judged_items), 4) if judged_items else None
    shown = [r for r in required if credits_by_skill[str(r["key"])] > 0]
    thresholds = settings.thresholds
    if unread or (coverage is not None and coverage < thresholds["coverage"]):
        category = "review"
    elif total >= thresholds["strong"]:
        category = "strong"
    elif total >= thresholds["good"]:
        category = "good"
    elif total >= thresholds["partial"]:
        category = "partial"
    else:
        category = "limited"
    return {
        "version": SCORING_VERSION,
        "score": max(0, min(100, total)),
        "categories": categories,
        "match_category": category,
        "evidence_coverage": coverage,
        "required_coverage": round(len(shown) / len(required), 4) if required else None,
        "must_have_score": None if must_have is None else round(must_have, 4),
        "responsibilities_score": None if responsibilities is None else round(responsibilities, 4),
        "credits": credits_by_skill,
    }


# The lines a recruiter reads


def _duration(months: int) -> str:
    years, rest = divmod(max(0, months), 12)
    parts = [f"{years} year{'s' if years != 1 else ''}"] if years else []
    if rest or not years:
        parts.append(f"{rest} month{'s' if rest != 1 else ''}")
    return " ".join(parts)


def _short(text: str, limit: int = 90) -> str:
    cleaned = " ".join(str(text).split())
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1].rstrip() + "…"


def summary_lines(
    matching: Mapping[str, Any], scored: Mapping[str, Any]
) -> tuple[list[str], list[str], list[str]]:
    """Strengths, concerns and what is missing, written from the evidence (no AI)."""
    strengths: list[str] = []
    concerns: list[str] = []
    missing: list[str] = []
    for record in matching.get("skills") or []:
        name, status = str(record.get("name")), record.get("status")
        required = record.get("importance") == "required"
        if status == "match" and record.get("level") == "professional":
            months = int(record.get("months") or 0)
            length = f" for {_duration(months)}" if months >= 12 else ""
            strengths.append(f"{name}: used at work{length}")
        elif status == "partial" and record.get("level") == "mentioned":
            concerns.append(f"{name}: only listed, not shown in use")
        elif record.get("match") == "related" and record.get("source") == "rules":
            concerns.append(f"{name}: only a related skill shown ({record.get('via')})")
        if required and status == "no_match":
            missing.append(f"Required skill: {name}")
    for item in matching.get("criteria") or []:
        text, status = _short(str(item.get("text"))), item.get("status")
        if item.get("kind") == "responsibility":
            if status == "match":
                strengths.append(f"Shown: {text}")
            elif status in ("unknown", "no_match"):
                missing.append(f"Not shown: {text}")
        for flag in item.get("flags") or []:
            if flag in ("contradiction", "unsupported"):
                concerns.append(f"Check: {text} ({flag})")
    experience = matching.get("experience") or {}
    if (experience.get("seniority") or {}).get("alignment") == "below":
        concerns.append("Seniority below the job's, from titles and years")
    relevant = int(experience.get("relevant_months") or 0)
    if relevant >= 12:
        strengths.append(f"{_duration(relevant)} of relevant experience")
    return strengths[:5], concerns[:5], missing[:10]
