"""Words by their meaning, and explanations told from lists (ADR-0109; product audit Q57, Q62)."""

from __future__ import annotations

import pytest

from hirevion_core.engine import faq, meaning
from hirevion_core.engine.context import FaqEntry


@pytest.mark.parametrize(
    ("answer", "concept"),
    [
        ("We memoised the result so it isn't worked out twice", "caching"),
        ("Keep a copy on a follower that applies the log", "replication"),
        ("Each entry has an expiry so old values go away", "TTL"),
        ("I'd wait longer after each failure before trying again", "retry"),
        ("Requests carry a key, so doing it twice gives the same result twice", "idempotency"),
        ("Look at the explain plan", "query plan"),
        ("The dictionary gives constant time lookups", "hash map"),
        ("The list can be changed after it's made; modify in place", "mutability"),
        ("We roll back the release", "rollback"),
        ("Use a prepared statement", "SQL injection"),
    ],
)
def test_a_paraphrase_covers_the_concept(answer: str, concept: str) -> None:
    assert meaning.covers(answer, concept)


@pytest.mark.parametrize(
    ("answer", "concept"),
    [
        ("I would add more servers", "caching"),
        ("The button turns red", "transaction isolation"),
        ("We wrote a parser", "connection pool"),
    ],
)
def test_something_else_does_not(answer: str, concept: str) -> None:
    assert not meaning.covers(answer, concept)


def test_an_explanation_is_told_from_a_pile_of_keywords() -> None:
    listed = "pool size, timeout, retries, max connections, idle, backoff, jitter, queue, metrics"
    explained = (
        "I size the pool from the number of workers, because each one holds a connection while it "
        "waits, and I add a timeout so that a slow query can't hold them all"
    )
    assert not meaning.structure(listed).prose
    assert meaning.structure(explained).prose
    assert not meaning.structure("cache " * 40).prose
    # Too short to say: a brief spoken answer isn't called a list.
    assert meaning.structure("Connection pooling with timeouts").prose


FAQ = [
    FaqEntry("What is the salary range for this role?", "It is 12 to 18 lakh rupees a year."),
    FaqEntry("Can I work from home?", "Two days a week are in the office."),
    FaqEntry("How long until I hear back?", "Within five working days."),
    FaqEntry("How many days of annual leave are there?", "There are 24 days."),
    FaqEntry("What does the company do?", "It makes software for clinics."),
]


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        ("How much would I get paid?", "It is 12 to 18 lakh rupees a year."),
        ("what's the CTC for this position", "It is 12 to 18 lakh rupees a year."),
        ("Is this job remote?", "Two days a week are in the office."),
        ("Do I have to come to the office every day?", "Two days a week are in the office."),
        ("When will I know the result?", "Within five working days."),
        ("What happens next?", "Within five working days."),
        ("How many holidays do we get?", "There are 24 days."),
        ("Tell me about the company", "It makes software for clinics."),
    ],
)
def test_a_question_finds_its_faq_by_meaning(question: str, answer: str) -> None:
    found = faq.match(question, FAQ)
    assert found is not None and found.answer == answer


@pytest.mark.parametrize(
    "question",
    [
        "Is there a joining bonus on top of the salary for this role?",
        "Do you sponsor visas?",
        "Who would I report to?",
        "Is there a dress code?",
        "Which framework does the team use?",
    ],
)
def test_an_entry_about_something_else_is_never_used(question: str) -> None:
    assert faq.match(question, FAQ) is None


def test_the_first_of_two_equal_choices_wins() -> None:
    groups = [["query caching"], ["cache eviction"], ["replication"]]
    found = meaning.nearest("I put a cache in front of it", groups)
    assert found is not None and found[0] == 0 and found[1] == {"cache"}
    assert meaning.nearest("no overlap here", groups) is None
