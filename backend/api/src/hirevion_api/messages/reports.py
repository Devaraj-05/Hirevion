"""What comes back about emails (Q44; ADR-0121): a mail provider's reports, returned emails posted
by a mail server, and a candidate's own "no more of these". None has a session: a report is
believed for its signature, a candidate's choice for the signed link it came with.
"""

from __future__ import annotations

import logging
from typing import Annotated

import aiohttp
from fastapi import Depends, Request

from hirevion_api.deps import get_db
from hirevion_api.messages import schemas
from hirevion_api.messages.routes import mail_settings
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import rate_limited
from hirevion_api.routing import api_router
from hirevion_core.mail import events
from hirevion_core.mail.deliveries import DeliveryEvent, apply
from hirevion_core.messages import stopping
from hirevion_core.ratelimit import RateRule

log = logging.getLogger(__name__)
router = api_router(tags=["mail"])

_CERTIFICATE_MAX = 64 * 1024
_TIMEOUT = aiohttp.ClientTimeout(total=10)
Limited = Annotated[
    None, Depends(rate_limited(RateRule("mail-preferences", limit=60, period_seconds=60)))
]


class AwsPages:
    """Fetches from Amazon SNS's own addresses, and nowhere else; keeps the certificates."""

    def __init__(self) -> None:
        self._certificates: dict[str, bytes] = {}

    async def _get(self, url: str) -> bytes:
        if not events.sns_address(url):
            raise events.Unverified("not an Amazon SNS address")
        try:
            async with (
                aiohttp.ClientSession(timeout=_TIMEOUT) as http,
                http.get(url, allow_redirects=False) as answer,
            ):
                if answer.status != 200:
                    raise events.Unverified(f"Amazon SNS answered {answer.status}")
                return await answer.content.read(_CERTIFICATE_MAX)
        except (TimeoutError, aiohttp.ClientError) as error:
            raise ProblemError(
                503, "aws-unreachable", "Amazon SNS can't be reached; send this again"
            ) from error

    async def certificate(self, url: str) -> bytes:
        found = self._certificates.get(url)
        if found is None:
            found = await self._get(url)
            if len(self._certificates) > 20:
                self._certificates.clear()
            self._certificates[url] = found
        return found

    async def confirm(self, url: str) -> None:
        await self._get(url)


async def _body(request: Request) -> bytes:
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > events.MAX_BYTES:
        raise ProblemError(413, "report-too-large", "The report is too large")
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > events.MAX_BYTES:
            raise ProblemError(413, "report-too-large", "The report is too large")
    return body


def _refused(error: events.Unverified) -> ProblemError:
    log.warning("A report about an email was refused: %s", error)
    return ProblemError(401, "report-refused", "Request refused")


def _off() -> ProblemError:
    return ProblemError(404, "not-found", "Not found")


async def _apply(request: Request, found: list[DeliveryEvent]) -> None:
    for event in found:
        await apply(get_db(request), event)


@router.post("/mail/events/sendgrid", status_code=204)
async def sendgrid_events(request: Request) -> None:
    """SendGrid's signed event webhook."""
    settings = mail_settings(request)
    if settings.mail_events != "sendgrid" or not settings.sendgrid_webhook_key:
        raise _off()
    body = await _body(request)
    try:
        found = events.sendgrid_events(settings.sendgrid_webhook_key, body, request.headers)
    except events.Unverified as error:
        raise _refused(error) from error
    await _apply(request, found)


@router.post("/mail/events/ses", status_code=204)
async def ses_events(request: Request) -> None:
    """Amazon SES's reports, through an SNS topic. The topic's own "confirm this address" is
    answered here too."""
    settings = mail_settings(request)
    if settings.mail_events != "ses" or not settings.ses_topic_arn:
        raise _off()
    pages: AwsPages = request.app.state.aws_pages
    try:
        message = events.sns_message(await _body(request))
        await events.verify_sns(message, settings.ses_topic_arn, pages.certificate)
        if message.get("Type") == "SubscriptionConfirmation":
            await pages.confirm(str(message.get("SubscribeURL")))
            log.info("Amazon SNS will report about emails here from now on")
            return
    except events.Unverified as error:
        raise _refused(error) from error
    if message.get("Type") == "Notification":
        await _apply(request, events.ses_events(message))


@router.post("/mail/events/bounce-message", status_code=204)
async def bounce_message(request: Request) -> None:
    """An email a mail server returned, as it is (RFC 3464), posted with its HMAC-SHA256."""
    secret = mail_settings(request).mail_events_secret.get_secret_value()
    if not secret:
        raise _off()
    body = await _body(request)
    try:
        events.verify_posted(secret, body, request.headers.get(events.SIGNATURE_HEADER, ""))
    except events.Unverified as error:
        raise _refused(error) from error
    await _apply(request, events.bounce_events(body))


# The link in each message


@router.get("/mail/preferences/{token}")
async def get_mail_preference(token: str, request: Request, _: Limited) -> schemas.Preference:
    """Whether the person this link was sent to still gets messages. Changes nothing: mail
    programs open the links in an email before anybody does."""
    organization_id, candidate_id = stopping.read(mail_settings(request), token)
    async with get_db(request).tenant(organization_id) as session:
        found = await stopping.preference(session, candidate_id)
    return schemas.Preference(company=found.company, stopped=found.stopped)


@router.post("/mail/preferences/{token}/stop")
async def stop_messages(token: str, request: Request, _: Limited) -> schemas.Preference:
    """No more messages from this organisation's recruiters; its emails about an interview still
    come. Also what a mail program's own "unsubscribe" button sends (RFC 8058)."""
    organization_id, candidate_id = stopping.read(mail_settings(request), token)
    async with get_db(request).tenant(organization_id) as session:
        found = await stopping.stop(session, candidate_id)
    return schemas.Preference(company=found.company, stopped=found.stopped)


@router.post("/mail/preferences/{token}/resume")
async def resume_messages(token: str, request: Request, _: Limited) -> schemas.Preference:
    organization_id, candidate_id = stopping.read(mail_settings(request), token)
    async with get_db(request).tenant(organization_id) as session:
        found = await stopping.resume(session, candidate_id)
    return schemas.Preference(company=found.company, stopped=found.stopped)
