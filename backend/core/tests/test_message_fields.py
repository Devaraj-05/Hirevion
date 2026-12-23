"""What a message may hold (ADR-0121): the fields and nothing else."""

import pytest

from hirevion_core.access.errors import Invalid
from hirevion_core.mail.render import render
from hirevion_core.messages.defaults import DEFAULTS
from hirevion_core.messages.fields import BODY_MAX, FIELDS, check, fill, first_name
from hirevion_core.models.message import PURPOSES

VALUES = {name: f"<{name}>" for name in FIELDS}


def test_fields_are_filled_in_and_a_value_is_never_read_for_fields() -> None:
    values = {**VALUES, "name": "{{company}}"}
    assert fill("Hi {{ name }}, {{job}}", values) == "Hi {{company}}, <job>"


@pytest.mark.parametrize(
    ("subject", "body", "code", "field"),
    [
        ("Hi", "Hello {{salary}}", "unknown-field", "body"),
        ("{{ 7*7 }}", "Hello", "unknown-field", "subject"),
        ("Hi", "Hello {{name.__class__}}", "unknown-field", "body"),
        ("Hi", "Hello {{name", "unfinished-field", "body"),
        ("Hi", "Hello name}}", "unfinished-field", "body"),
        ("  \n ", "Hello", "message-empty", "subject"),
        ("Hi", " \r\n ", "message-empty", "body"),
        ("Hi", "x" * (BODY_MAX + 1), "message-too-long", "body"),
    ],
)
def test_anything_else_is_refused_while_it_is_written(
    subject: str, body: str, code: str, field: str
) -> None:
    with pytest.raises(Invalid) as refused:
        check(subject, body)
    assert (refused.value.code, refused.value.field) == (code, field)


def test_a_subject_is_one_line_and_holds_no_control_characters() -> None:
    subject, body = check("Hello\r\nBcc: someone@example.test\x00", "One\r\ntwo\rthree\x07")
    assert subject == "Hello Bcc: someone@example.test"
    assert body == "One\ntwo\nthree"


@pytest.mark.parametrize(
    ("name", "greeting"),
    [
        ("Asha Rao", "Asha"),
        ("A. Rao", "A. Rao"),
        ("Zoya", "Zoya"),
        ("Li", "Li"),
        ("K S Rao", "K S Rao"),
    ],
)
def test_the_name_to_greet_by(name: str, greeting: str) -> None:
    assert first_name(name) == greeting


@pytest.mark.parametrize("locale", ["en-IN", "en-US"])
@pytest.mark.parametrize("purpose", PURPOSES)
def test_the_product_s_own_texts_hold_only_known_fields(locale: str, purpose: str) -> None:
    text = DEFAULTS[locale][purpose]
    subject, body = check(text.subject, text.body)
    assert "{{" not in fill(subject + body, VALUES)
    if purpose == "rejected":
        assert "reason" not in body.lower()


def test_the_email_shows_the_text_as_it_was_written_and_runs_nothing() -> None:
    mail = render(
        "candidate_message",
        "en-IN",
        {
            "subject": "About <b>you</b>",
            "body": "Hello <script>alert(1)</script>\nSee https://acme.example/a?b=1&c=2."
            '\n\n"Bye" {{ 7*7 }}',
            "organization": "Acme",
            "support_email": "help@acme.example",
            "stop_link": "https://candidate.example/emails/x",
        },
    )
    assert mail.subject == "About <b>you</b>"
    assert "<script>alert(1)</script>\nSee https://acme.example/a?b=1&c=2." in mail.text
    assert "https://candidate.example/emails/x" in mail.text
    assert "<script>" not in mail.html and "&lt;script&gt;" in mail.html
    assert '<a href="https://acme.example/a?b=1&amp;c=2">' in mail.html
    assert "{{ 7*7 }}" in mail.html  # written, not worked out
