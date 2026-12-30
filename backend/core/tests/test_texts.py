"""Texts to candidates without a database (Q113; ADR-0153): numbers, words, the three providers
against stand-ins that answer as their documentation says, and what their reports are taken for."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest

from hirevion_core.access.errors import Invalid
from hirevion_core.interviews.invitations import _said_in_text
from hirevion_core.models import Interview, TextSettings
from hirevion_core.texts import settings as text_settings
from hirevion_core.texts.numbers import masked, normalise
from hirevion_core.texts.providers import (
    Heard,
    Meta,
    Msg91,
    Outgoing,
    Provider,
    Refused,
    Report,
    TryLater,
    Twilio,
    Uncertain,
    Unverified,
    means_stop,
)
from hirevion_core.texts.service import next_hour
from hirevion_core.texts.wording import FIELDS, PURPOSES, TEXTS, segments, short, text, to_register

from .fake_texts import (
    ACCOUNT,
    APP_SECRET,
    META_TOKEN,
    MSG91_KEY,
    MSG91_SECRET,
    PHONE_ID,
    TOKEN,
    VERIFY,
    FakeTexts,
    meta_report,
    msg91_report,
    twilio_report,
)

INDIAN = "+919876543210"
ADDRESS = "https://app.hirevion.localhost/api/v1/texts/events/twilio/1"
TWILIO = Twilio(ACCOUNT, TOKEN, "+15005550006", "+14155238886")
MSG91 = Msg91(MSG91_KEY, "HRVION", MSG91_SECRET)
META = Meta(PHONE_ID, META_TOKEN, APP_SECRET, VERIFY)


@pytest.mark.parametrize(
    ("written", "country", "number"),
    [
        ("98765 43210", "IN", INDIAN),
        ("098765-43210", "IN", INDIAN),
        ("+91 (98765) 43210", "US", INDIAN),
        ("0091 98765 43210", "IN", INDIAN),
        ("(415) 555-2671", "US", "+14155552671"),
        ("1 415 555 2671", "US", "+14155552671"),
        ("+44 7911 123456", "IN", "+447911123456"),
    ],
)
def test_numbers_become_e164(written: str, country: str, number: str) -> None:
    assert normalise(written, country=country) == number


@pytest.mark.parametrize("written", ["12345", "+91 12345 67890", "+1 155 555 2671", "call me", ""])
def test_what_is_no_mobile_number_is_refused(written: str) -> None:
    with pytest.raises(Invalid):
        normalise(written)


def test_a_number_is_shown_without_its_middle() -> None:
    assert masked(INDIAN) == "+91 •••• 3210"


WORST = {"code": "123456", "job": "W" * 30, "when": "book by 28 Dec, 10:00 AM +0545"}


@pytest.mark.parametrize("locale", sorted(TEXTS))
@pytest.mark.parametrize("purpose", PURPOSES)
def test_each_text_names_the_company_and_tells_nothing_private(purpose, locale) -> None:  # type: ignore[no-untyped-def]
    values = {name: WORST[name] for name in FIELDS[purpose]}
    written = text(
        purpose, values, locale=locale, company="Acme", page="https://c.example/i", stop=True
    )
    assert "Acme" in written and "{" not in written
    assert segments(written) <= 2
    for word in ("score", "%", "password", "reject", "select", "token", "result"):
        assert word not in written.casefold()


def test_a_text_is_registered_with_its_places_marked() -> None:
    def shown(place: str) -> str:
        return to_register(
            "reminder", locale="en-IN", company="Acme", page="https://c", stop=True, place=place
        )

    assert shown("{#var#}") == ("Acme: reminder of your interview for {#var#}, {#var#}. https://c")
    assert "##VAR1##, ##VAR2##" in shown("##VARN##")
    assert "{{1}}, {{2}}" in shown("{{N}}")


def test_a_long_job_title_fits_its_place() -> None:
    fitted = short("Principal  Software Development Engineer in Test")
    assert len(fitted) <= 30 and fitted.startswith("Principal Software") and fitted.endswith("...")


@pytest.mark.parametrize(
    ("body", "count"),
    [("a" * 160, 1), ("a" * 161, 2), ("a" * 307, 3), ("न" * 70, 1), ("न" * 71, 2), ("😀" * 35, 1)],
)
def test_sms_are_counted_as_they_are_charged(body: str, count: int) -> None:
    assert segments(body) == count


def test_nobody_is_texted_at_night_where_they_are() -> None:
    late = datetime(2026, 12, 28, 16, 0, tzinfo=UTC)  # 21:30 in India, 8:00 in San Francisco
    assert next_hour(late, "Asia/Kolkata") == datetime(2026, 12, 29, 2, 30, tzinfo=UTC)
    assert next_hour(late, "America/Los_Angeles") == late
    early = datetime(2026, 12, 28, 1, 0, tzinfo=UTC)  # 6:30 in India
    assert next_hour(early, "Asia/Kolkata") == datetime(2026, 12, 28, 2, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    "words", ["STOP", " stop. ", "Stop all", "UNSUBSCRIBE", "रुकें", "बंद करें", "opt out"]
)
def test_words_that_end_the_texts(words: str) -> None:
    assert means_stop(words)


@pytest.mark.parametrize("words", ["I'll stop by at five", "when does it end?", "", "yes"])
def test_other_answers_end_nothing(words: str) -> None:
    assert not means_stop(words)


# The providers


def outgoing(channel: str = "sms", number: str = INDIAN, **more: object) -> Outgoing:
    given: dict[str, object] = {
        "body": "Acme: hello",
        "values": ("Engineer", "28 Dec"),
        "template": None,
        "language": "en",
        "callback": ADDRESS,
        **more,
    }
    return Outgoing(channel, number, **given)  # type: ignore[arg-type]


async def send(fake: FakeTexts, provider: Provider, message: Outgoing):  # type: ignore[no-untyped-def]
    async with httpx.AsyncClient(transport=fake.transport) as client:
        return await provider.send(client, message)


async def test_twilio_takes_an_sms_and_a_whatsapp_template() -> None:
    fake = FakeTexts()
    accepted = await send(fake, TWILIO, outgoing())
    assert accepted.provider_id == fake.sent[0]["id"]
    assert (accepted.segments, accepted.cost) == (None, None)  # both come later at Twilio
    sms = fake.sent[0]
    assert (sms["To"], sms["From"], sms["Body"], sms["StatusCallback"]) == (
        INDIAN,
        "+15005550006",
        "Acme: hello",
        ADDRESS,
    )
    await send(fake, TWILIO, outgoing("whatsapp", template="HX" + "b" * 32))
    whatsapp = fake.sent[1]
    assert (whatsapp["To"], whatsapp["From"]) == (f"whatsapp:{INDIAN}", "whatsapp:+14155238886")
    assert json.loads(whatsapp["ContentVariables"]) == {"1": "Engineer", "2": "28 Dec"}
    assert "Body" not in whatsapp
    service = Twilio(ACCOUNT, TOKEN, "MG" + "c" * 32, "")
    await send(fake, service, outgoing())
    assert fake.sent[2]["MessagingServiceSid"].startswith("MG") and "From" not in fake.sent[2]


async def test_msg91_takes_a_registered_template_and_nothing_else() -> None:
    fake = FakeTexts()
    accepted = await send(fake, MSG91, outgoing(template="64f1a2b3c4d5"))
    [sent] = fake.sent
    assert accepted.provider_id == sent["id"]
    assert (sent["mobiles"], sent["VAR1"], sent["VAR2"]) == ("919876543210", "Engineer", "28 Dec")
    assert (sent["flow_id"], sent["sender"]) == ("64f1a2b3c4d5", "HRVION")
    with pytest.raises(Refused, match="template_missing"):
        await send(fake, MSG91, outgoing())


async def test_meta_takes_a_template_a_code_and_free_words() -> None:
    fake = FakeTexts()
    await send(fake, META, outgoing("whatsapp", template="interview_reminder", language="en_US"))
    template = fake.sent[0]["template"]
    assert template["name"] == "interview_reminder" and template["language"] == {"code": "en_US"}
    assert [one["text"] for one in template["components"][0]["parameters"]] == [
        "Engineer",
        "28 Dec",
    ]
    code = outgoing("whatsapp", template="code", values=("123456",), is_code=True)
    await send(fake, META, code)
    assert [one["type"] for one in fake.sent[1]["template"]["components"]] == ["body", "button"]
    await send(fake, META, outgoing("whatsapp"))
    assert fake.sent[2]["text"] == {"body": "Acme: hello"}


def _raises(error: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def says(_: httpx.Request) -> httpx.Response:
        raise error

    return says


@pytest.mark.parametrize("provider", [TWILIO, MSG91, META])
@pytest.mark.parametrize(
    ("says", "error"),
    [
        (lambda _: httpx.Response(429), TryLater),
        (lambda _: httpx.Response(503), TryLater),
        (_raises(httpx.ConnectError("no route")), TryLater),
        # It may have gone out: it isn't sent again.
        (lambda _: httpx.Response(500), Uncertain),
        (_raises(httpx.ReadTimeout("no answer")), Uncertain),
        (lambda _: httpx.Response(401, json={"message": "no"}), Refused),
    ],
)
async def test_what_may_be_sent_again(provider, says, error) -> None:  # type: ignore[no-untyped-def]
    fake = FakeTexts()
    fake.says = says
    channel = "whatsapp" if provider is META else "sms"
    with pytest.raises(error):
        await send(fake, provider, outgoing(channel, template="t1"))


async def test_twilio_says_that_somebody_opted_out() -> None:
    fake = FakeTexts()
    fake.opted_out.add(INDIAN)
    with pytest.raises(Refused) as refused:
        await send(fake, TWILIO, outgoing())
    assert refused.value.opted_out and refused.value.detail.startswith("21610")


def test_twilio_s_own_example_of_a_signature() -> None:
    # https://www.twilio.com/docs/usage/webhooks/webhooks-security
    body = (
        b"CallSid=CA1234567890ABCDE&Caller=%2B12349013030&Digits=1234&From=%2B12349013030"
        b"&To=%2B18005551212"
    )
    address = "https://mycompany.com/myapp.php?foo=1&bar=2"
    example = Twilio(ACCOUNT, "12345", "", "")
    signed = {"x-twilio-signature": "0/KCTR6DLpKmkAf8muzZqo1nDgQ="}
    assert example.read(address, body, signed) == []
    with pytest.raises(Unverified):
        example.read(address, body.replace(b"1234&", b"1235&"), signed)


def test_twilio_reports_and_answers() -> None:
    body, headers = twilio_report(ADDRESS, MessageSid="SM1", MessageStatus="delivered")
    assert TWILIO.read(ADDRESS, body, headers) == [Report("SM1", "delivered")]
    with pytest.raises(Unverified):
        TWILIO.read(ADDRESS.replace("/1", "/2"), body, headers)
    body, headers = twilio_report(
        ADDRESS, MessageSid="SM1", MessageStatus="undelivered", ErrorCode="21610"
    )
    assert TWILIO.read(ADDRESS, body, headers) == [Report("SM1", "failed", "Twilio 21610", True)]
    body, headers = twilio_report(
        ADDRESS, MessageSid="SM2", SmsStatus="received", From=f"whatsapp:{INDIAN}", Body="Stop"
    )
    assert TWILIO.read(ADDRESS, body, headers) == [Heard("whatsapp", INDIAN, "Stop")]


def test_msg91_reports_are_believed_for_the_secret() -> None:
    body, headers = msg91_report(
        {"requestId": "r1", "status": "1", "telNum": "919876543210"},
        {"requestId": "r2", "status": 9, "failureReason": ""},
        {"requestId": "r3", "status": "77"},
    )
    assert MSG91.read("", body, headers) == [
        Report("r1", "delivered"),
        Report("r2", "failed", "the number is on the do-not-disturb list"),
    ]
    with pytest.raises(Unverified):
        MSG91.read("", body, {"x-hirevion-secret": "guess"})
    with pytest.raises(Unverified):  # no secret set: nothing can be believed
        Msg91(MSG91_KEY, "HRVION", "").read("", body, {"x-hirevion-secret": ""})


def test_meta_asks_once_then_signs_what_it_reports() -> None:
    asked = {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"}
    assert META.challenge(asked) == "1158201444"
    with pytest.raises(Unverified):
        META.challenge({**asked, "hub.verify_token": "guess"})
    body, headers = meta_report(
        {
            "statuses": [
                {"id": "wamid.1", "status": "read"},
                {"id": "wamid.2", "status": "failed", "errors": [{"code": 131047, "title": "Old"}]},
            ],
            "messages": [{"from": "919876543210", "type": "text", "text": {"body": "STOP"}}],
        }
    )
    assert META.read("", body, headers) == [
        Report("wamid.1", "read"),
        Report("wamid.2", "failed", "131047: Old"),
        Heard("whatsapp", INDIAN, "STOP"),
    ]
    with pytest.raises(Unverified):
        META.read("", body + b" ", headers)


# What India and WhatsApp ask for


def chosen(**more: object) -> TextSettings:
    given: dict[str, object] = {"sms_provider": "twilio", "whatsapp_provider": "meta"}
    row = TextSettings(organization_id=uuid4(), enabled=True, config={}, templates={})
    for name, value in {**given, **more}.items():
        setattr(row, name, value)
    return row


def test_an_indian_number_needs_the_dlt_registration() -> None:
    row = chosen()
    assert text_settings.lacks(row, "sms", "invitation", number=INDIAN) == "template_missing"
    assert text_settings.lacks(row, "sms", "invitation", number="+14155552671") is None
    row.config = {"dlt_entity_id": "1" * 19, "dlt_header": "HRVION"}
    assert text_settings.lacks(row, "sms", "invitation", number=INDIAN) == "template_missing"
    row.templates = {"sms": {"invitation": {"dlt_id": "2" * 19}}}
    assert text_settings.lacks(row, "sms", "invitation", number=INDIAN) is None
    assert text_settings.lacks(row, "sms", "reminder", number=INDIAN) == "template_missing"
    row.sms_provider = "msg91"  # sends its own templates only
    assert text_settings.lacks(row, "sms", "invitation", number=INDIAN) == "template_missing"
    row.enabled = False
    assert text_settings.lacks(row, "sms", "invitation", number=INDIAN) == "not_set_up"


def test_whatsapp_takes_free_words_only_after_they_wrote() -> None:
    now = datetime(2026, 12, 28, 12, tzinfo=UTC)

    def lacks(row: TextSettings, hour: int | None) -> str | None:
        heard = now.replace(day=27, hour=hour) if hour is not None else None
        return text_settings.lacks(
            row, "whatsapp", "message", number=INDIAN, heard_at=heard, now=now
        )

    assert lacks(chosen(), None) == "template_missing"
    assert lacks(chosen(), 11) == "template_missing"  # 25 hours ago
    assert lacks(chosen(), 13) is None  # 23 hours ago
    assert lacks(chosen(templates={"whatsapp": {"message": {"id": "sent_email"}}}), None) is None


def test_the_price_is_what_the_administrator_entered() -> None:
    row = chosen(config={"sms_price": "0.25", "currency": "INR"})
    assert text_settings.price(row, "sms") == (Decimal("0.25"), "INR")
    assert text_settings.price(row, "whatsapp") is None


# What a text says about an interview's time


@pytest.mark.parametrize(
    ("kind", "said", "given"),
    [
        ("invitation", ("invitation", ""), {}),
        ("reminder", ("reminder", "from 28 Dec, 10:00 AM IST"), {}),
        ("reminder", ("reminder", "until 30 Dec, 10:30 PM IST"), {"reminder": "closes"}),
        ("reminder", ("change", ""), {"reminder": "new_times"}),
        ("booking", ("booking", "28 Dec, 10:00 AM IST"), {}),
        ("booking", ("change", ""), {"change": "cancelled"}),
        ("cancellation", ("change", ""), {}),
    ],
)
def test_the_text_that_goes_beside_each_email(kind, said, given) -> None:  # type: ignore[no-untyped-def]
    interview = Interview(
        timezone="Asia/Kolkata",
        locale="en-IN",
        starts_at=datetime(2026, 12, 28, 4, 30, tzinfo=UTC),
        expires_at=datetime(2026, 12, 30, 17, 0, tzinfo=UTC),
    )
    chosen = {"reminder": "opens", "change": "booked", **given}
    assert _said_in_text(interview, kind, chosen["reminder"], chosen["change"]) == said  # type: ignore[arg-type]
    assert len(said[1]) <= 30
    interview.locale, interview.timezone = "en-US", "America/Los_Angeles"
    _, when = _said_in_text(interview, kind, chosen["reminder"], chosen["change"])  # type: ignore[arg-type]
    assert when == "" or re.search(r"Dec (27|30), \d+:\d\d [AP]M PST$", when)
