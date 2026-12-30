"""What may be asked, and how it is explained.

Every question can be left out or answered "I'd rather not say", and no question is asked in a
country where the law doesn't use it: caste category is asked in India only, veteran status and
the United States' race and ethnicity groups there only.

The race and ethnicity groups are those of the EEO-1 report (component 1), which New York City's
rules for automated hiring tools use for their yearly audit (6 RCNY § 5-300, "Category")."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from hirevion_core.access.errors import Invalid

NOTICE_VERSION = "protected-details-2026-12-23"
DECLINED = "prefer_not_to_say"

OPTIONS: dict[str, tuple[str, ...]] = {
    "sex": ("female", "male", "another"),
    "age_band": ("under_25", "25_34", "35_44", "45_54", "55_or_over"),
    "disability": ("yes", "no"),
    "caste_category": ("general", "obc", "sc", "st", "ews"),
    "race_ethnicity": (
        "hispanic_or_latino",
        "white",
        "black_or_african_american",
        "native_hawaiian_or_pacific_islander",
        "asian",
        "native_american_or_alaska_native",
        "two_or_more_races",
    ),
    "veteran": ("yes", "no"),
}
COUNTRIES: dict[str, tuple[str, ...]] = {
    "IN": ("sex", "age_band", "disability", "caste_category"),
    "US": ("sex", "race_ethnicity", "age_band", "disability", "veteran"),
    "other": ("sex", "age_band", "disability"),
}

NOTICE: dict[str, tuple[str, ...]] = {
    "en-IN": (
        "Answering is your choice. It makes no difference to your application.",
        "Nobody who decides about your application can see your answers, not even that you gave "
        "them. They are kept apart from your application, sealed, and without your name.",
        "The company sees only figures about large groups, to check that its hiring is fair.",
        "You can change or delete your answers here at any time. They are deleted by themselves "
        "when the time you agree to below is over.",
    ),
}
NOTICE["en-US"] = NOTICE["en-IN"]


def allowed(country: str) -> tuple[str, ...]:
    return COUNTRIES.get(country, COUNTRIES["other"])


def checked_questions(country: str, questions: Sequence[str]) -> list[str]:
    """The questions an organisation chose, in the usual order; refuses one its country has no
    use for."""
    if country not in COUNTRIES:
        raise Invalid("unknown-country", "Choose a country", field="country")
    possible = allowed(country)
    if wrong := [question for question in questions if question not in possible]:
        raise Invalid("question-not-allowed", f"{wrong[0]} can't be asked there", field="questions")
    return [question for question in possible if question in questions]


def checked_answers(asked: Sequence[str], answers: Mapping[str, str | None]) -> dict[str, str]:
    """The answers given; a question left out isn't one."""
    out: dict[str, str] = {}
    for question, answer in answers.items():
        if question not in asked:
            raise Invalid("not-asked", "That isn't asked", field=question)
        if answer is None:
            continue
        if answer != DECLINED and answer not in OPTIONS[question]:
            raise Invalid("unknown-answer", "Choose one of the answers", field=question)
        out[question] = answer
    return out
