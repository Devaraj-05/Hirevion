"""The candidate's own questions (PRD §35; product audit Q57), whenever they ask them: matched to
the organisation's FAQ, the only source of an answer, so the AI never invents a company fact. A
question the FAQ doesn't cover is passed on to the hiring team.

The match is by meaning, with a table rather than a model, because it happens between two spoken
sentences: `job_topics()` says what a question is about (pay, leave, working from home, what
happens next, ...), and an entry about the same thing answers it whatever its wording. Shared
words decide the rest. An entry about something else is never used, however many words it
shares: "is there a bonus on the salary?" isn't answered by the salary.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from hirevion_core import interview_languages as languages
from hirevion_core.engine import meaning
from hirevion_core.engine.context import FaqEntry

_STOPWORD_TEXT = """
a an and are as at be been being but by can could do does did for from get got had has
have how i if in into is it its just let like may me might more most my no not of on or
our out over please should so some such tell than that the their them then there these
they this those to too us very was we were what when where which while who whom why will
with would you your yours about any also am anything know want wondering question
questions ask
"""
STOPWORDS = frozenset(_STOPWORD_TEXT.split())
MIN_SCORE = 0.5
QUESTION_WORDS = 30
"""A longer turn isn't one question to the company; it is an answer that asks something."""

_NARROW = frozenset({"bonus", "equity", "benefits", "leave", "relocation", "visa"})
"""Asked beside something wider ("a bonus on top of the salary"), these are what is asked about."""


def has_a_question(text: str) -> bool:
    """ "Yes, I have a question": they have one, and haven't asked it yet."""
    return any(h.has_one.search(h.fold(meaning.plain(text))) for h in languages.hearings(text))


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def terms(text: str) -> set[str]:
    return {
        _stem(word)
        for word in re.findall(r"[a-z0-9]+", languages.gloss(text).lower())
        if word not in STOPWORDS and len(word) > 1
    }


def job_topics(text: str) -> frozenset[str]:
    """What a question about the job is about: `{"pay"}`, `{"remote", "hours"}`, ..."""
    flat = meaning.plain(text)
    return frozenset(
        topic
        for hearing in languages.hearings(flat)
        for topic, pattern in hearing.job_topics.items()
        if pattern.search(hearing.fold(flat))
    )


def asks(text: str) -> bool:
    """Whether `text` is put as a question or a request to know. Speech-to-text often leaves the
    question mark out, so how it starts counts as much."""
    flat = meaning.plain(text)
    return flat.endswith("?") or any(h.asks.search(h.fold(flat)) for h in languages.hearings(flat))


def about_the_job(text: str) -> bool:
    """Whether, in the middle of the interview, the candidate is asking about the company, the
    role, the process or the pay rather than answering (product audit Q57). Strict: an answer
    taken for a question would be lost."""
    flat = meaning.plain(text)
    if len(flat.split()) > QUESTION_WORDS or not asks(flat):
        return False
    if len(flat.rpartition("?")[2].split()) > 3 and "?" in flat:
        return False  # they asked it to answer it: "What happens to the salary? We index it."
    return bool(job_topics(flat)) and any(
        h.job_sure.search(h.fold(flat)) or h.job_scope.search(h.fold(flat))
        for h in languages.hearings(flat)
    )


def match(question: str, faq: Sequence[FaqEntry]) -> FaqEntry | None:
    """The FAQ entry that answers the candidate's question, or None. One about the same topic
    does, and one that shares at least half its question's words (two of them, or one for a
    one-word entry), unless the two are plainly about different things."""
    asked_terms, asked_topics = terms(question), job_topics(question)
    asked_meaning = meaning.concepts(question)
    best: tuple[float, int, FaqEntry] | None = None
    for index, entry in enumerate(faq):
        wanted, topics = terms(entry.question), job_topics(entry.question)
        shared_topics = asked_topics & topics
        if asked_topics and topics and not shared_topics:
            continue
        if asked_topics & _NARROW and not shared_topics & _NARROW:
            continue
        score = 0.0
        if wanted and asked_terms:
            shared = len(asked_terms & wanted)
            if shared >= min(2, len(wanted)) and shared / len(wanted) >= MIN_SCORE:
                score = shared / len(wanted)
            entry_meaning = meaning.concepts(entry.question)
            alike = len(asked_meaning & entry_meaning)
            if (
                alike >= min(2, len(entry_meaning))
                and alike / max(1, len(entry_meaning)) >= MIN_SCORE
            ):
                score = max(score, alike / len(entry_meaning))
        if shared_topics:
            # The same subject in other words; closer the fewer other subjects either one has.
            score += len(shared_topics) / len(asked_topics | topics)
        if score <= 0:
            continue
        candidate = (score, -index, entry)
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    return best[2] if best else None
