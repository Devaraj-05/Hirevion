"""Text and WhatsApp messages (Q113; ADR-0153): the organisation's settings, a candidate's own
agreement in the portal, what was sent about an application, and the providers' reports.

- **Keys go in and never come out:** the settings only say which are there.
- **Only the candidate agrees.** No route lets a recruiter turn texts on for somebody.
- **A report has no session.** It is believed for its signature, made with a key the organisation
  and its provider share, so it can only touch that organisation."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.deps import client_ip, get_db
from hirevion_api.portal.deps import CurrentCandidate
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce
from hirevion_api.routing import api_router
from hirevion_core.access.errors import NotFound
from hirevion_core.access.scope import job_scope_clause, resource_scope
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.mail.settings import MailSettings
from hirevion_core.models import (
    Application,
    CandidateAccount,
    Job,
    TextConsent,
    TextMessage,
    TextSettings,
)
from hirevion_core.ratelimit import RateRule
from hirevion_core.texts import consent, reports, service
from hirevion_core.texts import settings as text_settings
from hirevion_core.texts.numbers import masked
from hirevion_core.texts.providers import MSG91_HEADER, Unverified
from hirevion_core.texts.wording import CHANNELS, PURPOSES, to_register

log = logging.getLogger(__name__)
router = api_router(tags=["text-messages"])

Manages = Annotated[Principal, requires("admin.integrations.manage")]
ManagesStepped = Annotated[Principal, requires("admin.integrations.manage", step_up=True)]
Views = Annotated[Principal, requires("candidates.view")]

REPORT_MAX = 256 * 1024
AGREEMENTS_BY_ACCOUNT = RateRule("text-consent-account", 20, 3600, fail_closed=True)

TextChannel = Literal["sms", "whatsapp"]
TextPurpose = Literal[
    "code", "invitation", "reminder", "booking", "change", "help_answered", "message"
]
TextProvider = Literal["twilio", "msg91", "meta"]
TextKey = Literal[
    "twilio_auth_token",
    "msg91_auth_key",
    "msg91_report_secret",
    "meta_access_token",
    "meta_app_secret",
    "meta_verify_token",
]
TextStatus = Literal["waiting", "sending", "sent", "delivered", "read", "failed", "skipped"]
TextReason = Literal[
    "stopped",
    "too_late",
    "limit",
    "not_set_up",
    "template_missing",
    "credentials",
    "refused",
    "unreachable",
    "unknown",
    "keys",
]


# Settings


class TextTemplateIds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(default="", max_length=200, description="The provider's id or name for it.")
    dlt_id: str = Field(default="", max_length=30, description="India's DLT template id.")
    language: str = Field(default="", max_length=10, description="A WhatsApp template's language.")


class TextToRegister(BaseModel):
    """One text, as it is entered for approval: the words must be the same everywhere."""

    purpose: TextPurpose
    dlt: str = Field(description="For the operators' DLT platform: values are {#var#}.")
    msg91: str = Field(description="For MSG91: values are ##VAR1##.")
    whatsapp: str = Field(description="For Twilio and Meta: values are {{1}}.")
    goes_to: list[Literal["india", "elsewhere", "whatsapp"]] = Field(
        description="Where it can go with the approvals entered so far."
    )


class TextCost(BaseModel):
    currency: str
    amount: float


class TextMonth(BaseModel):
    """This month so far. The cost is what the settings say a text costs, or the provider did."""

    sent: int
    failed: int
    costs: list[TextCost]


class TextSettingsView(BaseModel):
    enabled: bool
    sms_provider: Literal["twilio", "msg91"] | None
    whatsapp_provider: Literal["twilio", "meta"] | None
    config: dict[str, str]
    templates: dict[TextChannel, dict[TextPurpose, TextTemplateIds]]
    keys_present: list[TextKey]
    missing: dict[TextChannel, list[str]] = Field(
        description="What each chosen provider still needs before texts can be turned on."
    )
    per_day: int
    company: str = Field(description="The name candidates read in the texts.")
    report_addresses: dict[TextProvider, str] = Field(
        description="Where each provider is told to send its reports, and what candidates answer."
    )
    msg91_header: str = Field(description="The header MSG91 sends the report secret in.")
    texts: list[TextToRegister]
    month: TextMonth


class TextSettingsChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    sms_provider: Literal["twilio", "msg91"] | None
    whatsapp_provider: Literal["twilio", "meta"] | None
    config: dict[str, Annotated[str, Field(max_length=100)] | None] = Field(
        max_length=20, description="What isn't named stays; an empty one is removed."
    )
    templates: dict[TextChannel, dict[TextPurpose, TextTemplateIds]]
    keys: dict[TextKey, Annotated[str, Field(max_length=500)]] = Field(
        default_factory=dict,
        description="Sealed, never shown again. What isn't named stays; an empty one is removed.",
    )
    per_day: int = Field(ge=0, le=100_000)


def _sealing(request: Request) -> IntegrationSettings:
    settings: IntegrationSettings = request.app.state.integrations
    return settings


def _mail(request: Request) -> MailSettings:
    settings: MailSettings = request.app.state.mail
    return settings


async def _view(request: Request, principal: Principal) -> TextSettingsView:
    organization_id = principal.organization_id
    mail = _mail(request)
    async with own_tenant(request, principal) as session:
        # Nothing is saved for who only looks.
        row = await text_settings.load(session, organization_id) or TextSettings(
            organization_id=organization_id, enabled=False, config={}, templates={}, per_day=500
        )
        known = set(text_settings.keys(row, _sealing(request)))
        company = await text_settings.company_name(session, organization_id, row)
        sent, failed, spent = await service.month(session, datetime.now(UTC))
    texts = []
    for purpose in PURPOSES:
        written = {
            place: to_register(
                purpose,
                locale="en-IN",
                company=company,
                page=service.page(mail),
                stop=service.can_answer(row, "whatsapp" if place == "{{N}}" else "sms"),
                place=place,
            )
            for place in ("{#var#}", "##VARN##", "{{N}}")
        }
        goes_to: list[Literal["india", "elsewhere", "whatsapp"]] = []
        if row.sms_provider and text_settings.approved(row, "sms", purpose, indian=True):
            goes_to.append("india")
        if row.sms_provider and text_settings.approved(row, "sms", purpose, indian=False):
            goes_to.append("elsewhere")
        if row.whatsapp_provider and text_settings.approved(row, "whatsapp", purpose, indian=True):
            goes_to.append("whatsapp")
        texts.append(
            TextToRegister(
                purpose=purpose,
                dlt=written["{#var#}"],
                msg91=written["##VARN##"],
                whatsapp=written["{{N}}"],
                goes_to=goes_to,
            )
        )
    return TextSettingsView(
        enabled=row.enabled,
        sms_provider=row.sms_provider,  # type: ignore[arg-type]
        whatsapp_provider=row.whatsapp_provider,  # type: ignore[arg-type]
        config={name: str(value) for name, value in row.config.items()},
        templates=row.templates,  # type: ignore[arg-type]
        keys_present=[name for name in text_settings.SECRETS if name in known],  # type: ignore[misc]
        missing={
            channel: text_settings.missing(row, channel, known)
            for channel in CHANNELS
            if text_settings.provider_for(row, channel)
        },
        per_day=row.per_day,
        company=company,
        report_addresses={
            name: text_settings.callback(mail.web_origin, name, organization_id)
            for name in ("twilio", "msg91", "meta")
        },
        msg91_header=MSG91_HEADER,
        texts=texts,
        month=TextMonth(
            sent=sent,
            failed=failed,
            costs=[TextCost(currency=one.currency, amount=float(one.amount)) for one in spent],
        ),
    )


@router.get("/organization/text-messages")
async def get_text_settings(request: Request, principal: Manages) -> TextSettingsView:
    """Who sends the texts, what is still missing, and the texts to have approved, word for word."""
    return await _view(request, principal)


@router.put("/organization/text-messages")
async def save_text_settings(
    body: TextSettingsChanges, request: Request, principal: ManagesStepped
) -> TextSettingsView:
    """422 `texts-incomplete` when it is turned on before the provider has all it needs."""
    async with own_tenant(request, principal) as session:
        await text_settings.save(
            session,
            principal.actor(request),
            _sealing(request),
            enabled=body.enabled,
            sms_provider=body.sms_provider,
            whatsapp_provider=body.whatsapp_provider,
            config=body.config,
            templates={
                channel: {purpose: ids.model_dump() for purpose, ids in texts.items()}
                for channel, texts in body.templates.items()
            },
            secrets=cast("dict[str, str | None]", body.keys),
            per_day=body.per_day,
        )
    return await _view(request, principal)


# A candidate's own choice


class TextAgreement(BaseModel):
    """One way of getting texts, and whether the candidate agreed to it."""

    channel: TextChannel
    offered: bool = Field(description="False: the company doesn't send these at the moment.")
    wording: str = Field(description="What the candidate agrees to; kept as they read it.")
    agreed: bool
    number: str | None = Field(description="The proved number, most of it hidden.")
    agreed_at: datetime | None
    agreed_wording: str | None
    stopped_at: datetime | None
    code_sent_to: str | None = Field(description="A number whose code is still waited for.")


class TextAgree(BaseModel):
    number: str = Field(min_length=5, max_length=30)
    agreed: Literal[True] = Field(description="They ticked the words of `wording` themselves.")


class TextCode(BaseModel):
    code: str = Field(min_length=4, max_length=12)


def _agreement(state: consent.ChannelState, now: datetime) -> TextAgreement:
    row = state.consent
    waits = (
        row is not None
        and row.pending_number is not None
        and row.code_expires_at is not None
        and row.code_expires_at > now
    )
    return TextAgreement(
        channel=state.channel,
        offered=state.offered,
        wording=state.wording,
        agreed=row is not None and row.active,
        number=masked(row.number) if row and row.active and row.number else None,
        agreed_at=row.agreed_at if row else None,
        agreed_wording=row.wording if row else None,
        stopped_at=row.stopped_at if row else None,
        code_sent_to=masked(str(row.pending_number)) if row and waits else None,
    )


async def _agreements(request: Request, context: CurrentCandidate) -> list[TextAgreement]:
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        found = await consent.states(session, account)
        return [_agreement(state, datetime.now(UTC)) for state in found]


@router.get("/portal/text-messages")
async def list_text_agreements(request: Request, context: CurrentCandidate) -> list[TextAgreement]:
    """Empty when the company sends no texts."""
    return await _agreements(request, context)


@router.post("/portal/text-messages/{channel}")
async def agree_to_texts(
    channel: TextChannel,
    body: TextAgree,
    request: Request,
    response: Response,
    context: CurrentCandidate,
) -> list[TextAgreement]:
    """Sends a code to the number; nothing else is sent to it before the code comes back. 409
    `too-many-codes` after three in an hour."""
    await enforce(request, response, AGREEMENTS_BY_ACCOUNT, str(context.account_id))
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await consent.ask(
            session,
            account,
            channel,
            body.number,
            sealing=_sealing(request),
            now=datetime.now(UTC),
        )
    return await _agreements(request, context)


@router.post("/portal/text-messages/{channel}/confirm")
async def confirm_texts(
    channel: TextChannel,
    body: TextCode,
    request: Request,
    response: Response,
    context: CurrentCandidate,
) -> list[TextAgreement]:
    """The code that came. From now on texts go to this number."""
    await enforce(request, response, AGREEMENTS_BY_ACCOUNT, str(context.account_id))
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        _, right = await consent.confirm(
            session,
            account,
            channel,
            body.code,
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
            now=datetime.now(UTC),
        )
    # Said after the transaction, which counted the wrong try.
    if not right:
        said = "This isn't the code we sent"
        errors = [{"detail": said, "pointer": "#/code"}]
        raise ProblemError(422, "wrong-code", said, errors=errors)
    return await _agreements(request, context)


@router.delete("/portal/text-messages/{channel}")
async def stop_texts(
    channel: TextChannel, request: Request, context: CurrentCandidate
) -> list[TextAgreement]:
    """No more texts, from this moment; what waited to be sent isn't."""
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await consent.stop(
            session,
            account,
            channel,
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
            now=datetime.now(UTC),
        )
    return await _agreements(request, context)


# What was sent, for the hiring team


class CandidateText(BaseModel):
    id: UUID
    purpose: TextPurpose
    channel: TextChannel
    number: str = Field(description="Most of it hidden.")
    text: str
    status: TextStatus
    reason: TextReason | None
    detail: str | None = Field(description="What the provider said about a failure.")
    created_at: datetime
    due_at: datetime
    sent_at: datetime | None


class CandidateTexts(BaseModel):
    agreed: list[TextChannel] = Field(description="What the candidate agreed to, as it is now.")
    items: list[CandidateText]


@router.get("/applications/{application_id}/texts")
async def list_application_texts(
    application_id: UUID, request: Request, principal: Views
) -> CandidateTexts:
    """The texts to the candidate about this job, and what became of each."""
    async with own_tenant(request, principal) as session:
        candidate_id = await session.scalar(
            select(Application.candidate_id)
            .join(Job, Job.id == Application.job_id)
            .where(
                Application.id == application_id,
                job_scope_clause(await resource_scope(session, principal.user_id)),
            )
        )
        if candidate_id is None:
            raise NotFound("application-not-found", "No such application")
        agreed = [
            row.channel
            for row in await session.scalars(
                select(TextConsent)
                .where(TextConsent.candidate_id == candidate_id)
                .order_by(TextConsent.channel)
            )
            if row.active
        ]
        items = [_text(row) for row in await service.texts_of(session, application_id)]
    return CandidateTexts(agreed=cast("list[TextChannel]", agreed), items=items)


def _text(row: TextMessage) -> CandidateText:
    return CandidateText(
        id=row.id,
        purpose=row.purpose,  # type: ignore[arg-type]
        channel=row.channel,  # type: ignore[arg-type]
        number=masked(row.number),
        text=row.body,
        status=row.status,  # type: ignore[arg-type]
        reason=row.reason,  # type: ignore[arg-type]
        detail=row.detail,
        created_at=row.created_at,
        due_at=row.due_at,
        sent_at=row.sent_at,
    )


# What providers report


def _refused(error: Unverified) -> ProblemError:
    log.warning("A report about a text was refused: %s", error)
    return ProblemError(401, "report-refused", "Request refused")


async def _body(request: Request) -> bytes:
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > REPORT_MAX:
            raise ProblemError(413, "report-too-large", "The report is too large")
    return body


@router.post("/texts/events/{provider}/{organization_id}", status_code=204)
async def text_events(provider: TextProvider, organization_id: UUID, request: Request) -> None:
    """What became of texts, and what candidates answered: STOP holds at once."""
    body = await _body(request)
    # The address the provider was given, not the one a proxy made of it: the signature covers it.
    address = text_settings.callback(_mail(request).web_origin, provider, organization_id)
    async with get_db(request).tenant(organization_id) as session:
        known = await reports.provider_of(session, organization_id, provider, _sealing(request))
        try:
            found = known.read(address, body, request.headers)
        except Unverified as error:
            raise _refused(error) from error
        await reports.apply(session, provider, found, datetime.now(UTC))


@router.get("/texts/events/meta/{organization_id}", response_class=PlainTextResponse)
async def confirm_text_events(organization_id: UUID, request: Request) -> str:
    """Meta asks this once, when the address is entered there."""
    async with get_db(request).tenant(organization_id) as session:
        try:
            return await reports.answer_meta(
                session, organization_id, request.query_params, _sealing(request)
            )
        except Unverified as error:
            raise _refused(error) from error
