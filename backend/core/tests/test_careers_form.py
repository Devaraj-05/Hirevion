"""The careers form without a database (Q104; ADR-0151): the page's ticket and the work for the
sender's computer, the job's own questions, addresses, and what is agreed to."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from itertools import count
from uuid import uuid4

import pytest
from pydantic import SecretStr

from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.careers import consent, forms
from hirevion_core.careers.page import check_slug, check_url
from hirevion_core.careers.questions import Question, check_answers, check_questions
from hirevion_core.mail.settings import MailSettings

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
MAIL = MailSettings(mail_key=SecretStr("MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE="))
OTHER = MailSettings(mail_key=SecretStr("QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVphYmNkZWY="))


def test_a_ticket_is_for_one_job_and_a_while() -> None:
    job = uuid4()
    ticket = forms.issue(MAIL, job, NOW)
    read = forms.read(MAIL, ticket, job, NOW + timedelta(seconds=20))
    assert read.issued_at == NOW
    assert forms.issue(MAIL, job, NOW) != ticket  # each page has its own

    with pytest.raises(Conflict, match="form-too-fast"):
        forms.read(MAIL, ticket, job, NOW + timedelta(seconds=1))
    for settings, value, job_id, now in (
        (MAIL, ticket, uuid4(), NOW + timedelta(minutes=1)),  # another job
        (OTHER, ticket, job, NOW + timedelta(minutes=1)),  # not our signature
        (MAIL, ticket, job, NOW + timedelta(hours=25)),  # left open for a day
        (MAIL, ticket[:-2] + "AA", job, NOW + timedelta(minutes=1)),
        (MAIL, "", job, NOW),
        (MAIL, "!" * 70, job, NOW),
        (MAIL, "€" * 70, job, NOW),
    ):
        with pytest.raises(Invalid, match="form-stale"):
            forms.read(settings, value, job_id, now)


def test_the_work_is_checked() -> None:
    ticket = forms.issue(MAIL, uuid4(), NOW)

    def good(number: int) -> bool:
        digest = hashlib.sha256(f"{ticket}:{number}".encode()).digest()
        return digest[0] == 0 and digest[1] < 16  # twelve zero bits

    solution = next(number for number in count() if good(number))
    assert forms.worked(ticket, str(solution), bits=12)
    assert not forms.worked(ticket, str(solution + 1), bits=12) or good(solution + 1)
    for junk in ("", "x", "-1", "٣", "1" * 21):
        assert not forms.worked(ticket, junk, bits=1)


@pytest.mark.parametrize(
    ("address", "network"),
    [
        ("203.0.113.77", "203.0.113.0/24"),
        ("::ffff:203.0.113.77", "203.0.113.0/24"),
        ("2001:db8:1:2::5", "2001:db8:1::/48"),
        ("unknown", "unknown"),
    ],
)
def test_the_network_of_an_address(address: str, network: str) -> None:
    assert forms.network(address) == network


QUESTIONS = [
    Question("a", "text", "Why this job?"),
    Question("b", "choice", "Where would you work?", True, ("Pune", "Chennai")),
    Question("c", "number", "Months of notice?"),
    Question("d", "yes_no", "Can you start in March?", True),
]


def test_answers_are_kept_with_the_question_as_it_was_asked() -> None:
    kept = check_answers(
        QUESTIONS,
        {"a": "  I like it.\r\nReally. ", "b": "Pune", "c": "1,000.50", "d": "no", "z": "?"},
    )
    assert [(item["id"], item["answer"]) for item in kept] == [
        ("a", "I like it.\nReally."),
        ("b", "Pune"),
        ("c", "1000.5"),
        ("d", "no"),
    ]
    assert kept[1]["label"] == "Where would you work?" and kept[1]["kind"] == "choice"
    assert check_answers(QUESTIONS, {"b": "Pune", "d": "yes"})[0]["answer"] is None


@pytest.mark.parametrize(
    ("given", "code", "field"),
    [
        ({"d": "yes"}, "answer-required", "answers/b"),
        ({"b": "Delhi", "d": "yes"}, "answer-choice", "answers/b"),
        ({"b": "Pune", "d": "perhaps"}, "answer-choice", "answers/d"),
        ({"b": "Pune", "d": "yes", "c": "two"}, "answer-number", "answers/c"),
        ({"b": "Pune", "d": "yes", "c": "NaN"}, "answer-number", "answers/c"),
        ({"b": "Pune", "d": "yes", "a": "x" * 2001}, "too-long", "answers/a"),
    ],
)
def test_a_wrong_answer_names_its_question(given: dict[str, str], code: str, field: str) -> None:
    with pytest.raises(Invalid) as refused:
        check_answers(QUESTIONS, given)
    assert (refused.value.code, refused.value.field) == (code, field)


@pytest.mark.parametrize(
    ("question", "code", "field"),
    [
        (Question("a", "text", "  "), "required", "questions/0/label"),
        (Question("a", "text", "x" * 301), "too-long", "questions/0/label"),
        (
            Question("a", "choice", "Which?", options=("One", " One ")),
            "options",
            "questions/0/options",
        ),
        (Question("A!", "text", "Why?"), "question-id", "questions/0/id"),
        (Question("a", "text", "Are you married?"), "protected-topic", "questions/0/label"),
        (Question("a", "text", "What is your caste?"), "protected-topic", "questions/0/label"),
    ],
)
def test_a_question_the_form_may_not_ask(question: Question, code: str, field: str) -> None:
    with pytest.raises(Invalid) as refused:
        check_questions([question])
    assert (refused.value.code, refused.value.field) == (code, field)


def test_the_number_of_questions_and_their_ids() -> None:
    assert check_questions(QUESTIONS) == QUESTIONS
    with pytest.raises(Invalid, match="question-id"):
        check_questions([QUESTIONS[0], QUESTIONS[0]])
    with pytest.raises(Invalid, match="too-many"):
        check_questions([Question(f"q{n}", "text", "Why?") for n in range(13)])


def test_page_addresses() -> None:
    assert check_slug(" Acme-2 ") == "acme-2"
    for bad in ("", "ab", "-acme", "acme-", "a--b", "acme jobs", "ácme", "x" * 61):
        with pytest.raises(Invalid, match="slug-invalid"):
            check_slug(bad)
    for reserved in ("confirm", "careers", "admin"):
        with pytest.raises(Invalid, match="slug-reserved"):
            check_slug(reserved)
    assert check_url(" https://acme.example/privacy ") == "https://acme.example/privacy"
    assert check_url("") is None
    for bad in (
        "http://acme.example",
        "javascript:alert(1)",
        "https://",
        "https://a@b.example",
        "https://[x",
    ):
        with pytest.raises(Invalid, match="url-invalid"):
            check_url(bad)


def test_what_is_agreed_to_is_kept_in_its_own_words() -> None:
    kept = consent.answered("Acme", "en-IN", {"application", "ai_screening"}, NOW, future_days=365)
    items = {item["purpose"]: item for item in kept["items"]}
    assert items["application"]["accepted"] and items["ai_screening"]["accepted"]
    assert items["future_jobs"]["accepted"] is False
    assert items["future_jobs"]["text"].startswith("Acme may also keep my details")
    assert kept["notice_version"] == consent.NOTICE_VERSION
    assert kept["policies"]["privacy"]  # the version that was linked
    for missing in ("application", "ai_screening"):
        with pytest.raises(Invalid) as refused:
            consent.answered(
                "Acme", "en-IN", {"application", "ai_screening"} - {missing}, NOW, future_days=365
            )
        assert refused.value.field == f"agree/{missing}"
    asks = consent.asks("Acme", "en-US", future_days=365)
    assert [(ask.purpose, ask.required) for ask in asks] == [
        ("application", True),
        ("ai_screening", True),
        ("future_jobs", False),
    ]
