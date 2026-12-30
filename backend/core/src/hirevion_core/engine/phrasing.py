"""Whose words the interviewer uses, and the key terms that prime speech-to-text.

Every sentence is the language pack's (`hirevion_core.interview_languages`, ADR-0161): greetings,
transitions, acknowledgements, generated and resume questions, follow-up templates, guardrail
answers, recaps and the close. They are fixed texts, so the plan never waits on a model and every
fallback reads naturally. How the voice says technical terms is `pronunciation.py`'s.
"""

from __future__ import annotations

from hirevion_core.engine.state import InterviewState
from hirevion_core.interview_languages import Phrases, pack_for
from hirevion_core.models.coding import LANGUAGE_NAMES


def of(interview: InterviewState | str | None) -> Phrases:
    """What the interviewer says in this interview's language."""
    language = interview.language if isinstance(interview, InterviewState) else interview
    return pack_for(language).phrases


def keyterms(state: InterviewState, limit: int = 50) -> list[str]:
    """Terms that prime speech-to-text: the skills, the job title, the languages the coding
    question may be answered in (people talk about them while they code) and the resume's hooks."""
    coding = [LANGUAGE_NAMES.get(one, one) for one in state.coding.languages]
    terms: list[str] = []
    for value in [
        *(s.name for s in state.skills),
        state.job.title,
        state.job.company,
        *(coding if state.coding.enabled else []),
    ]:
        if value and value.casefold() not in {term.casefold() for term in terms}:
            terms.append(value)
    for hook in state.resume:
        if hook.label and hook.label not in terms:
            terms.append(hook.label)
    return terms[:limit]
