"""ORM models. Importing this package registers every table on `Base.metadata`."""

from hirevion_core.models.ai_invocation import AiInvocation
from hirevion_core.models.api_key import ApiKey
from hirevion_core.models.audit_log import AuditLog
from hirevion_core.models.auth_token import AuthToken
from hirevion_core.models.booking import Booking, BookingPage, BookingSlot
from hirevion_core.models.branding import BrandLogo
from hirevion_core.models.candidate import (
    Application,
    Candidate,
    CandidateSearch,
    CandidateSkill,
)
from hirevion_core.models.candidate_account import CandidateAccount, CandidateToken
from hirevion_core.models.candidate_device import (
    CandidateDevice,
    CandidateOtp,
    CandidateRefreshToken,
)
from hirevion_core.models.candidate_portal import CandidateRequest, CandidateWebSession
from hirevion_core.models.careers import CareersApplication, CareersPage, JobPosting
from hirevion_core.models.coding import CodingKit, CodingRun, CodingSubmission, CodingTelemetry
from hirevion_core.models.costs import AiBudgetNotice, BackupRun, InterviewCost
from hirevion_core.models.department import Department
from hirevion_core.models.desktop_release import AppCheck, DesktopChannel, DesktopRelease
from hirevion_core.models.document import Document
from hirevion_core.models.embedding_rebuild import EmbeddingRebuild
from hirevion_core.models.evaluation import (
    Evaluation,
    HumanScore,
    HumanScoreSheet,
    QuestionEvaluation,
)
from hirevion_core.models.feature_flag import FeatureFlag
from hirevion_core.models.governance import LegalHold
from hirevion_core.models.help import HelpMessage, HelpRequest
from hirevion_core.models.idempotency_key import IdempotencyKey
from hirevion_core.models.identity_check import IdentityCheck, IdentityPhoto
from hirevion_core.models.integration import Integration, IntegrationLink, IntegrationRun
from hirevion_core.models.interview import (
    Interview,
    InterviewEvent,
    InterviewReviewer,
    Invitation,
)
from hirevion_core.models.interview_config import (
    InterviewTemplate,
    InterviewTemplateVersion,
    OrganizationSettings,
    Question,
    QuestionVersion,
)
from hirevion_core.models.interview_session import (
    Accommodation,
    CandidateQuestion,
    Consent,
    InterviewAnswer,
    InterviewQuestion,
    InterviewQuestionPlan,
    InterviewSession,
    SystemCheckResult,
    Transcript,
    TranscriptSegment,
    WorkspaceSnapshot,
)
from hirevion_core.models.job import Job, JobRequirement, JobSkill, JobVersion
from hirevion_core.models.job_round import JobRound, RoundMove
from hirevion_core.models.message import (
    CandidateMessage,
    MailBlock,
    MailDelivery,
    MessageBatch,
    MessageTemplate,
    MessageTemplateVersion,
)
from hirevion_core.models.notification import (
    CandidateUpdateMark,
    Notification,
    NotificationSettings,
)
from hirevion_core.models.organization import Organization
from hirevion_core.models.outbox_event import OutboxEvent
from hirevion_core.models.passage import DocumentPassage
from hirevion_core.models.passkey import Passkey
from hirevion_core.models.past_candidates import (
    FutureJobConsent,
    PastCandidateContact,
    ProtectedDetailsSettings,
)
from hirevion_core.models.proctoring import (
    AppCategory,
    AppRule,
    ProctorEvent,
    ProctorEventReview,
    ProctorEvidence,
    ProctorSession,
)
from hirevion_core.models.quota import Quota
from hirevion_core.models.recording import Recording, RecordingSegment
from hirevion_core.models.reporting import (
    ApplicationOutcome,
    ApplicationStatusHistory,
    CandidateNote,
    HiringInput,
    Report,
    ReportExport,
    ScoreChange,
)
from hirevion_core.models.role import Role, RolePermission, UserRole
from hirevion_core.models.scim import ScimGroup, ScimGroupMember, ScimUser
from hirevion_core.models.screening import (
    ApplicationHistory,
    RequirementVerification,
    ScreeningConfig,
    ScreeningResult,
)
from hirevion_core.models.skill import Skill, SkillAlias, SkillRelation
from hirevion_core.models.sso import SsoConnection, SsoIdentity, VerifiedDomain
from hirevion_core.models.support import ProblemReport
from hirevion_core.models.team import Team, TeamMember
from hirevion_core.models.text_message import TextConsent, TextMessage, TextSettings
from hirevion_core.models.third_eye import ThirdEyePairing
from hirevion_core.models.usage_event import UsageEvent
from hirevion_core.models.user import MfaRecoveryCode, User
from hirevion_core.models.web_session import WebSession
from hirevion_core.models.webhook import WebhookDelivery, WebhookEndpoint

__all__ = [
    "Accommodation",
    "AiBudgetNotice",
    "AiInvocation",
    "ApiKey",
    "AppCategory",
    "AppCheck",
    "AppRule",
    "Application",
    "ApplicationHistory",
    "ApplicationOutcome",
    "ApplicationStatusHistory",
    "AuditLog",
    "AuthToken",
    "BackupRun",
    "Booking",
    "BookingPage",
    "BookingSlot",
    "BrandLogo",
    "Candidate",
    "CandidateAccount",
    "CandidateDevice",
    "CandidateMessage",
    "CandidateNote",
    "CandidateOtp",
    "CandidateQuestion",
    "CandidateRefreshToken",
    "CandidateRequest",
    "CandidateSearch",
    "CandidateSkill",
    "CandidateToken",
    "CandidateUpdateMark",
    "CandidateWebSession",
    "CareersApplication",
    "CareersPage",
    "CodingKit",
    "CodingRun",
    "CodingSubmission",
    "CodingTelemetry",
    "Consent",
    "Department",
    "DesktopChannel",
    "DesktopRelease",
    "Document",
    "DocumentPassage",
    "EmbeddingRebuild",
    "Evaluation",
    "FeatureFlag",
    "FutureJobConsent",
    "HelpMessage",
    "HelpRequest",
    "HiringInput",
    "HumanScore",
    "HumanScoreSheet",
    "IdempotencyKey",
    "IdentityCheck",
    "IdentityPhoto",
    "Integration",
    "IntegrationLink",
    "IntegrationRun",
    "Interview",
    "InterviewAnswer",
    "InterviewCost",
    "InterviewEvent",
    "InterviewQuestion",
    "InterviewQuestionPlan",
    "InterviewReviewer",
    "InterviewSession",
    "InterviewTemplate",
    "InterviewTemplateVersion",
    "Invitation",
    "Job",
    "JobPosting",
    "JobRequirement",
    "JobRound",
    "JobSkill",
    "JobVersion",
    "LegalHold",
    "MailBlock",
    "MailDelivery",
    "MessageBatch",
    "MessageTemplate",
    "MessageTemplateVersion",
    "MfaRecoveryCode",
    "Notification",
    "NotificationSettings",
    "Organization",
    "OrganizationSettings",
    "OutboxEvent",
    "Passkey",
    "PastCandidateContact",
    "ProblemReport",
    "ProctorEvent",
    "ProctorEventReview",
    "ProctorEvidence",
    "ProctorSession",
    "ProtectedDetailsSettings",
    "Question",
    "QuestionEvaluation",
    "QuestionVersion",
    "Quota",
    "Recording",
    "RecordingSegment",
    "Report",
    "ReportExport",
    "RequirementVerification",
    "Role",
    "RolePermission",
    "RoundMove",
    "ScimGroup",
    "ScimGroupMember",
    "ScimUser",
    "ScoreChange",
    "ScreeningConfig",
    "ScreeningResult",
    "Skill",
    "SkillAlias",
    "SkillRelation",
    "SsoConnection",
    "SsoIdentity",
    "SystemCheckResult",
    "Team",
    "TeamMember",
    "TextConsent",
    "TextMessage",
    "TextSettings",
    "ThirdEyePairing",
    "Transcript",
    "TranscriptSegment",
    "UsageEvent",
    "User",
    "UserRole",
    "VerifiedDomain",
    "WebSession",
    "WebhookDelivery",
    "WebhookEndpoint",
    "WorkspaceSnapshot",
]
