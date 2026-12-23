"""What the message routes take and give (ADR-0121)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from hirevion_core.messages.fields import BODY_MAX, SUBJECT_MAX
from hirevion_core.messages.service import MAX_BULK, Draft

Purpose = Literal["general", "shortlisted", "selected", "rejected"]
SkipCode = Literal["no_address", "undeliverable", "stopped", "already_sent", "not_decided"]
MessageStatus = Literal[
    "scheduled",
    "waiting",
    "sent",
    "delivered",
    "bounced",
    "failed",
    "skipped",
    "cancelled",
]
MessageReason = Literal[
    "no_address",
    "undeliverable",
    "stopped",
    "already_sent",
    "not_decided",
    "cancelled",
    "decision_changed",
]


class TemplateText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=200)
    subject: str = Field(max_length=2 * SUBJECT_MAX)
    body: str = Field(max_length=2 * BODY_MAX)


class EmailTemplateBody(TemplateText):
    purpose: Purpose


class TemplateItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    purpose: Purpose
    name: str
    subject: str
    body: str
    version: int
    updated_at: datetime


class DefaultTemplate(BaseModel):
    """The product's own text, for a purpose the organisation has none for."""

    purpose: Purpose
    name: str
    subject: str
    body: str


class TemplateList(BaseModel):
    items: list[TemplateItem]
    defaults: list[DefaultTemplate]
    fields: list[str] = Field(description="The fields a text may hold, without their braces.")


class TemplateVersion(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    name: str
    subject: str
    body: str
    created_at: datetime


class EmailText(BaseModel):
    """The email that goes with a decision: its purpose is the decision."""

    model_config = ConfigDict(extra="forbid")

    subject: str = Field(max_length=2 * SUBJECT_MAX)
    body: str = Field(max_length=2 * BODY_MAX)
    template_id: UUID | None = None
    send_at: datetime | None = Field(None, description="When it goes out; at once when none.")

    def draft(self, purpose: str) -> Draft:
        return Draft(purpose, self.subject, self.body, self.template_id, self.send_at)


class MessageBody(EmailText):
    application_ids: list[UUID] = Field(min_length=1, max_length=MAX_BULK)
    purpose: Purpose = "general"
    again: bool = Field(False, description="Also to those who had this message before.")

    def draft(self, purpose: str | None = None) -> Draft:
        return Draft(
            purpose or self.purpose,
            self.subject,
            self.body,
            self.template_id,
            self.send_at,
            self.again,
        )


class AddressBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=320)


class PreviewBody(MessageBody):
    deciding: bool = Field(
        False, description="The decision isn't made yet: this is the email it would go with."
    )
    show: UUID | None = Field(None, description="Whose email to show; the first who gets one.")


class PreviewRecipient(BaseModel):
    application_id: UUID
    candidate_id: UUID
    name: str
    email: str | None
    job_title: str
    skip: SkipCode | None = Field(description="Why they would get nothing.")
    sent_before: datetime | None = Field(description="When they last had this message.")


class MessagePreview(BaseModel):
    recipients: list[PreviewRecipient]
    to: str | None
    subject: str
    text: str


class MessageItem(BaseModel):
    id: UUID
    application_id: UUID
    candidate_id: UUID
    name: str
    email: str | None
    status: MessageStatus
    reason: MessageReason | None
    detail: str | None = Field(description="What the mail server said.")
    subject: str
    text: str
    send_at: datetime | None
    sent_at: datetime | None
    settled_at: datetime | None


class BatchSummary(BaseModel):
    id: UUID
    purpose: Purpose
    subject: str
    template_name: str | None
    send_at: datetime | None
    created_at: datetime
    created_by_name: str | None
    counts: dict[MessageStatus, int] = Field(description="How many emails are in each state.")


class BatchDetail(BatchSummary):
    body: str
    items: list[MessageItem]


class NotTold(BaseModel):
    count: int
    application_ids: list[UUID] = Field(description="The first of them, as many as one send takes.")


class NotToldYet(BaseModel):
    """Those decided about who have had no email about it since."""

    shortlisted: NotTold
    selected: NotTold
    rejected: NotTold


class EmailOutcome(BaseModel):
    """What became of the email that went with a decision."""

    batch_id: UUID | None = Field(description="None when nobody could get it.")
    recipients: int
    skipped: int


class AddressBlock(BaseModel):
    reason: Literal["bounced", "complaint", "unsubscribed"]
    detail: str | None
    created_at: datetime


class CandidateEmail(BaseModel):
    """One email to the candidate: a message, or one about an interview."""

    id: UUID
    batch_id: UUID | None
    kind: Literal["message", "invitation", "reminder", "reschedule", "cancellation", "booking"]
    purpose: Purpose | None
    subject: str | None
    text: str | None
    status: MessageStatus | None = Field(description="None for one from before this was kept.")
    reason: MessageReason | None
    detail: str | None
    created_at: datetime
    send_at: datetime | None
    created_by_name: str | None


class CandidateEmails(BaseModel):
    address: str | None
    blocks: list[AddressBlock]
    items: list[CandidateEmail]


class Preference(BaseModel):
    company: str
    stopped: bool
