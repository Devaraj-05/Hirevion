"""The authorisation matrix: every API route against every role (master plan §14 SP-02 exit
criterion; ADR-0014).

Every route under /api/v1 is either guarded by `requires(...)` or listed in `UNGUARDED` with a
reason, so a later sub-project can't add an open route by accident. Each guarded route is then
called as each of the five system roles: a role holding none of the route's permissions must
get 403 `forbidden`, and a role holding one must get anything else.
"""

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from hirevion_api.app import create_app
from hirevion_api.auth.cookies import CSRF_COOKIE, SESSION_COOKIE
from hirevion_api.authz import UNGUARDED, ApiRoute, api_routes
from hirevion_api.settings import ApiSettings
from hirevion_core.db.session import Database
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.sessions import create_session
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7

ORIGIN = "https://app.hirevion.localhost"
ROLES = ("super_admin", "org_admin", "recruiter", "hiring_manager", "interviewer")
SETTINGS = ApiSettings(allowed_origins=ORIGIN, run_workers=False, ip_rate_limit=1_000_000)
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN)

# Listed at import, so each guarded route becomes its own test case.
ROUTES = api_routes(create_app(SETTINGS))
GUARDED = [route for route in ROUTES if route.requirement is not None]


def route_id(route: ApiRoute) -> str:
    return f"{route.method} {route.path}"


# Who may call what, written out so that any change to it shows up in review: route → (the
# permissions, any one of which is enough; whether a recent password confirmation is needed).
EXPECTED: dict[str, tuple[tuple[str, ...], bool]] = {
    "GET /api/v1/organization": (("admin.organization.manage",), False),
    "PATCH /api/v1/organization": (("admin.organization.manage",), False),
    "GET /api/v1/departments": (("admin.departments.manage", "admin.teams.manage"), False),
    "POST /api/v1/departments": (("admin.departments.manage",), False),
    "PATCH /api/v1/departments/{department_id}": (("admin.departments.manage",), False),
    "GET /api/v1/teams": (("admin.teams.manage", "admin.users.manage"), False),
    "POST /api/v1/teams": (("admin.teams.manage",), False),
    "PATCH /api/v1/teams/{team_id}": (("admin.teams.manage",), False),
    "GET /api/v1/teams/{team_id}/members": (("admin.teams.manage",), False),
    "PUT /api/v1/teams/{team_id}/members/{user_id}": (("admin.teams.manage",), False),
    "DELETE /api/v1/teams/{team_id}/members/{user_id}": (("admin.teams.manage",), False),
    "GET /api/v1/users": (("admin.users.manage", "admin.teams.manage"), False),
    "POST /api/v1/users": (("admin.users.manage",), True),
    "GET /api/v1/users/{user_id}": (("admin.users.manage",), False),
    "PATCH /api/v1/users/{user_id}": (("admin.users.manage",), False),
    "PUT /api/v1/users/{user_id}/roles": (("admin.users.manage",), True),
    "POST /api/v1/users/{user_id}/disable": (("admin.users.manage",), True),
    "POST /api/v1/users/{user_id}/enable": (("admin.users.manage",), True),
    "POST /api/v1/users/{user_id}/invitation": (("admin.users.manage",), True),
    "GET /api/v1/recruiters": (("admin.users.manage",), False),
    "GET /api/v1/recruiters/{user_id}": (("admin.users.manage",), False),
    "POST /api/v1/recruiters/{user_id}/reassign-jobs": (("admin.users.manage",), False),
    "DELETE /api/v1/users/{user_id}": (("admin.users.manage",), True),
    "GET /api/v1/roles": (("admin.roles.manage", "admin.users.manage"), False),
    "POST /api/v1/roles": (("admin.roles.manage",), True),
    "PATCH /api/v1/roles/{role_id}": (("admin.roles.manage",), True),
    "DELETE /api/v1/roles/{role_id}": (("admin.roles.manage",), True),
    "GET /api/v1/permissions": (("admin.roles.manage",), False),
    "GET /api/v1/platform/organizations": (("platform.organizations.manage",), False),
    "POST /api/v1/platform/organizations": (("platform.organizations.manage",), True),
    "POST /api/v1/platform/organizations/{organization_id}/suspend": (
        ("platform.organizations.manage",),
        True,
    ),
    "POST /api/v1/platform/organizations/{organization_id}/reactivate": (
        ("platform.organizations.manage",),
        True,
    ),
    "POST /api/v1/platform/organizations/{organization_id}/admins": (
        ("platform.organizations.manage",),
        True,
    ),
    "GET /api/v1/jobs": (("jobs.view",), False),
    "POST /api/v1/jobs": (("jobs.create",), False),
    "POST /api/v1/jobs/import": (("jobs.create",), False),
    "GET /api/v1/jobs/choices": (("jobs.view",), False),
    "GET /api/v1/jobs/{job_id}": (("jobs.view",), False),
    "PATCH /api/v1/jobs/{job_id}": (("jobs.create",), False),
    "POST /api/v1/jobs/{job_id}/status": (("jobs.create",), False),
    "GET /api/v1/jobs/{job_id}/versions": (("jobs.view",), False),
    "GET /api/v1/jobs/{job_id}/criteria": (("jobs.view",), False),
    "PUT /api/v1/jobs/{job_id}/criteria": (("jobs.create",), False),
    "GET /api/v1/jobs/{job_id}/must-haves": (("jobs.view",), False),
    "POST /api/v1/jobs/{job_id}/jd": (("jobs.create",), False),
    "GET /api/v1/jobs/{job_id}/jd": (("jobs.view",), False),
    "POST /api/v1/jobs/{job_id}/jd/apply": (("jobs.create",), False),
    "POST /api/v1/documents/{document_id}/retry": (("jobs.create", "candidates.manage"), False),
    "GET /api/v1/documents/{document_id}/download": (("candidates.view", "jobs.view"), False),
    "POST /api/v1/jobs/{job_id}/resumes": (("candidates.manage",), False),
    "GET /api/v1/jobs/{job_id}/resumes/summary": (("candidates.view",), False),
    "GET /api/v1/jobs/{job_id}/resumes": (("candidates.view",), False),
    "GET /api/v1/jobs/{job_id}/applications": (("candidates.view",), False),
    "POST /api/v1/candidates/search": (("candidates.view",), False),
    "GET /api/v1/candidates": (("candidates.view",), False),
    "GET /api/v1/candidates/{candidate_id}": (("candidates.view",), False),
    "GET /api/v1/jobs/{job_id}/screening-config": (("jobs.view",), False),
    "PUT /api/v1/jobs/{job_id}/screening-config": (("jobs.create",), False),
    "DELETE /api/v1/jobs/{job_id}/screening-config": (("jobs.create",), False),
    "GET /api/v1/screening-config": (("admin.organization.manage",), False),
    "PUT /api/v1/screening-config": (("admin.organization.manage",), False),
    "POST /api/v1/jobs/{job_id}/screen": (("candidates.manage",), False),
    "GET /api/v1/jobs/{job_id}/screening-summary": (("candidates.view",), False),
    "GET /api/v1/jobs/{job_id}/screening-results": (("candidates.view",), False),
    "GET /api/v1/applications/{application_id}/screening": (("candidates.view",), False),
    "POST /api/v1/applications/{application_id}/screening/requirements/{key}": (
        ("candidates.manage",),
        False,
    ),
    "DELETE /api/v1/applications/{application_id}/screening/requirements/{key}": (
        ("candidates.manage",),
        False,
    ),
    "POST /api/v1/jobs/{job_id}/applications/actions": (("candidates.manage",), False),
    "POST /api/v1/candidates/{candidate_id}/shortlist": (("candidates.manage",), False),
    "POST /api/v1/candidates/{candidate_id}/reject": (("candidates.manage",), False),
    "GET /api/v1/jobs/{job_id}/screening-results/export": (("candidates.view",), True),
    "GET /api/v1/skills": (("jobs.view",), False),
    "GET /api/v1/questions": (("questions.view",), False),
    "POST /api/v1/questions": (("questions.manage",), False),
    "POST /api/v1/questions/generate": (("questions.manage",), False),
    "GET /api/v1/questions/{question_id}": (("questions.view",), False),
    "PUT /api/v1/questions/{question_id}": (("questions.manage",), False),
    "GET /api/v1/questions/{question_id}/versions": (("questions.view",), False),
    # C9 (Q13, Q79): a coding question's tests and accepted approaches.
    "GET /api/v1/questions/{question_id}/coding-tests": (("questions.view",), False),
    "POST /api/v1/questions/{question_id}/coding-tests": (("questions.manage",), False),
    "PUT /api/v1/coding-tests/{kit_id}": (("questions.manage",), False),
    "GET /api/v1/interviews/{interview_id}/question-plan/coding-tests": (
        ("interviews.view",),
        False,
    ),
    "POST /api/v1/questions/{question_id}/approve": (("questions.manage",), False),
    "POST /api/v1/questions/{question_id}/archive": (("questions.manage",), False),
    "POST /api/v1/questions/{question_id}/restore": (("questions.manage",), False),
    "GET /api/v1/interview-templates": (("interviews.templates.view",), False),
    "POST /api/v1/interview-templates": (("interviews.templates.manage",), False),
    "POST /api/v1/interview-templates/skill-matrix": (("interviews.templates.view",), False),
    "GET /api/v1/interview-templates/{template_id}": (("interviews.templates.view",), False),
    "PATCH /api/v1/interview-templates/{template_id}": (("interviews.templates.manage",), False),
    "GET /api/v1/interview-templates/{template_id}/versions": (
        ("interviews.templates.view",),
        False,
    ),
    "GET /api/v1/interview-templates/{template_id}/skill-matrix": (
        ("interviews.templates.view",),
        False,
    ),
    "POST /api/v1/interview-templates/{template_id}/archive": (
        ("interviews.templates.manage",),
        False,
    ),
    "POST /api/v1/interview-templates/{template_id}/restore": (
        ("interviews.templates.manage",),
        False,
    ),
    "GET /api/v1/interview-defaults": (
        ("interviews.templates.view", "admin.organization.manage"),
        False,
    ),
    "PUT /api/v1/interview-defaults": (("admin.organization.manage",), False),
    "GET /api/v1/interviews": (("interviews.view",), False),
    "POST /api/v1/booking-pages/preview": (("interviews.manage",), False),
    "GET /api/v1/jobs/{job_id}/booking-pages": (("interviews.manage",), False),
    "POST /api/v1/booking-pages/{page_id}/times": (("interviews.manage",), False),
    "DELETE /api/v1/booking-pages/{page_id}/times/{time_id}": (("interviews.manage",), False),
    "PATCH /api/v1/booking-pages/{page_id}": (("interviews.manage",), False),
    "GET /api/v1/interviews/{interview_id}/calendar.ics": (("interviews.view",), False),
    "POST /api/v1/interviews": (("interviews.manage",), False),
    "POST /api/v1/interviews/bulk": (("interviews.manage",), False),
    "GET /api/v1/interviews/{interview_id}": (("interviews.view",), False),
    "GET /api/v1/interviews/{interview_id}/question-plan": (("interviews.view",), False),
    # C9 (Q64): changing an interview's questions needs what scheduling it needs.
    "POST /api/v1/interviews/{interview_id}/question-plan/questions": (
        ("interviews.manage",),
        False,
    ),
    "PATCH /api/v1/interviews/{interview_id}/question-plan/questions/{key}": (
        ("interviews.manage",),
        False,
    ),
    "DELETE /api/v1/interviews/{interview_id}/question-plan/questions/{key}": (
        ("interviews.manage",),
        False,
    ),
    "POST /api/v1/interviews/{interview_id}/question-plan/questions/{key}/replacement": (
        ("interviews.manage",),
        False,
    ),
    "PUT /api/v1/interviews/{interview_id}/question-plan/order": (("interviews.manage",), False),
    "POST /api/v1/interviews/{interview_id}/question-plan/approval": (
        ("interviews.manage",),
        False,
    ),
    "POST /api/v1/interviews/{interview_id}/question-plan/retry": (("interviews.manage",), False),
    "POST /api/v1/interviews/{interview_id}/invitation": (("interviews.manage",), False),
    "POST /api/v1/interviews/{interview_id}/reschedule": (("interviews.manage",), False),
    "POST /api/v1/interviews/{interview_id}/cancel": (("interviews.manage",), False),
    "PUT /api/v1/interviews/{interview_id}/language": (("interviews.manage",), False),
    "PUT /api/v1/interviews/{interview_id}/browser": (("interviews.manage",), False),
    "PUT /api/v1/interviews/{interview_id}/reviewers": (("interviews.manage",), False),
    "GET /api/v1/interviews/{interview_id}/transcript": (("interviews.view",), False),
    "PATCH /api/v1/interviews/{interview_id}/candidate-questions/{question_id}": (
        ("interviews.manage",),
        False,
    ),
    "GET /api/v1/interviews/{interview_id}/accommodations": (("interviews.view",), False),
    "GET /api/v1/interviews/{interview_id}/consent": (("interviews.view",), False),
    "GET /api/v1/help-requests/waiting": (("interviews.manage",), False),
    "GET /api/v1/interviews/{interview_id}/help-requests": (("interviews.manage",), False),
    "GET /api/v1/help-requests/{request_id}": (("interviews.manage",), False),
    "POST /api/v1/help-requests/{request_id}/seen": (("interviews.manage",), False),
    "POST /api/v1/help-requests/{request_id}/messages": (("interviews.manage",), False),
    "POST /api/v1/help-requests/{request_id}/more-time": (("interviews.manage",), False),
    "POST /api/v1/help-requests/{request_id}/close": (("interviews.manage",), False),
    # Support tools (ADR-0174).
    "GET /api/v1/interviews/{interview_id}/diagnostics": (("interviews.manage",), False),
    "GET /api/v1/interviews/{interview_id}/diagnostics/file": (("interviews.manage",), False),
    "GET /api/v1/problem-reports/{report_id}/log": (("interviews.manage",), False),
    "POST /api/v1/problem-reports/{report_id}/close": (("interviews.manage",), False),
    "GET /api/v1/interviews/{interview_id}/recordings": (("reports.interview.view",), False),
    "POST /api/v1/interviews/{interview_id}/accommodations/{accommodation_id}/decision": (
        ("interviews.manage",),
        False,
    ),
    "GET /api/v1/organization/interview-briefing": (
        ("interviews.templates.view", "admin.organization.manage"),
        False,
    ),
    "PUT /api/v1/organization/interview-briefing": (("admin.organization.manage",), False),
    "GET /api/v1/proctoring/{interview_id}": (("reports.proctoring.view",), False),
    "GET /api/v1/proctoring/{interview_id}/live": (("reports.proctoring.view",), False),
    "GET /api/v1/proctoring/{interview_id}/evidence": (("reports.proctoring.view",), False),
    "GET /api/v1/proctoring/{interview_id}/applications": (("reports.proctoring.view",), False),
    "POST /api/v1/proctoring/{interview_id}/events/{event_id}/review": (
        ("interviews.manage",),
        False,
    ),
    "POST /api/v1/proctoring/{interview_id}/observe": (("reports.proctoring.view",), False),
    "GET /api/v1/dashboard": (("dashboard.view",), False),
    # A6 SP-21: the analytics page; its CSV export also needs reports.export (checked inside).
    "GET /api/v1/analytics": (("reports.analytics.view",), False),
    "GET /api/v1/analytics/export": (("reports.analytics.view",), False),
    # C9 Q32: the resume scores beside what happened later; candidates.view is checked inside.
    "GET /api/v1/analytics/score-validity": (("reports.analytics.view",), False),
    # D5-1 SP-22: retention, legal holds, data-subject requests (erasure needs a step-up).
    "GET /api/v1/organization/retention": (("admin.retention.manage",), False),
    "PUT /api/v1/organization/retention": (("admin.retention.manage",), False),
    "GET /api/v1/legal-holds": (("admin.retention.manage",), False),
    "POST /api/v1/legal-holds": (("admin.retention.manage",), False),
    "POST /api/v1/legal-holds/{hold_id}/release": (("admin.retention.manage",), False),
    "GET /api/v1/candidates/{candidate_id}/data-export": (("candidates.requests.manage",), False),
    "POST /api/v1/candidates/{candidate_id}/erase": (("admin.retention.manage",), True),
    # D5-2 SP-22: the proctoring policy editor and the platform's app catalogue.
    "GET /api/v1/organization/identity-check": (("admin.proctoring.manage",), False),
    "PUT /api/v1/organization/identity-check": (("admin.proctoring.manage",), False),
    "GET /api/v1/interviews/{interview_id}/identity-check": (("reports.proctoring.view",), False),
    "GET /api/v1/interviews/{interview_id}/identity-check/photos/{photo_id}": (
        ("reports.proctoring.view",),
        False,
    ),
    "POST /api/v1/interviews/{interview_id}/identity-check/decision": (
        ("interviews.manage",),
        False,
    ),
    "GET /api/v1/organization/proctoring-policy": (("admin.proctoring.manage",), False),
    "PUT /api/v1/organization/proctoring-policy": (("admin.proctoring.manage",), False),
    "GET /api/v1/organization/app-rules": (("admin.proctoring.manage",), False),
    "POST /api/v1/organization/app-rules": (("admin.proctoring.manage",), False),
    "PATCH /api/v1/organization/app-rules/{rule_id}": (("admin.proctoring.manage",), False),
    "DELETE /api/v1/organization/app-rules/{rule_id}": (("admin.proctoring.manage",), False),
    "GET /api/v1/platform/app-categories": (("platform.app_catalog.manage",), False),
    "PUT /api/v1/platform/app-categories": (("platform.app_catalog.manage",), False),
    "GET /api/v1/platform/app-rules": (("platform.app_catalog.manage",), False),
    "POST /api/v1/platform/app-rules": (("platform.app_catalog.manage",), False),
    "PATCH /api/v1/platform/app-rules/{rule_id}": (("platform.app_catalog.manage",), False),
    "DELETE /api/v1/platform/app-rules/{rule_id}": (("platform.app_catalog.manage",), False),
    # D6-2 SP-20: integrations.
    "GET /api/v1/organization/integrations": (("admin.integrations.manage",), False),
    "GET /api/v1/organization/integrations/providers": (("admin.integrations.manage",), False),
    "POST /api/v1/organization/integrations": (("admin.integrations.manage",), True),
    "PATCH /api/v1/organization/integrations/{integration_id}": (
        ("admin.integrations.manage",),
        True,
    ),
    "DELETE /api/v1/organization/integrations/{integration_id}": (
        ("admin.integrations.manage",),
        True,
    ),
    "POST /api/v1/organization/integrations/{integration_id}/sync": (
        ("admin.integrations.manage",),
        False,
    ),
    "POST /api/v1/organization/integrations/{integration_id}/test": (
        ("admin.integrations.manage",),
        False,
    ),
    "GET /api/v1/organization/integrations/{integration_id}/runs": (
        ("admin.integrations.manage",),
        False,
    ),
    # D6-1 SP-20: API keys.
    "GET /api/v1/mail/domain-check": (("admin.organization.manage",), False),
    "GET /api/v1/mail/domain-check/summary": (("candidates.manage",), False),
    "GET /api/v1/organization/text-messages": (("admin.integrations.manage",), False),
    "PUT /api/v1/organization/text-messages": (("admin.integrations.manage",), True),
    "GET /api/v1/applications/{application_id}/texts": (("candidates.view",), False),
    "GET /api/v1/notifications": (("notifications.view",), False),
    "GET /api/v1/notifications/unread-count": (("notifications.view",), False),
    "POST /api/v1/notifications/read-all": (("notifications.view",), False),
    "GET /api/v1/notifications/settings": (("notifications.view",), False),
    "PUT /api/v1/notifications/settings": (("notifications.view",), False),
    "PATCH /api/v1/notifications/{notification_id}": (("notifications.view",), False),
    "DELETE /api/v1/notifications/{notification_id}": (("notifications.view",), False),
    "GET /api/v1/organization/webhooks": (("admin.webhooks.manage",), False),
    "POST /api/v1/organization/webhooks": (("admin.webhooks.manage",), True),
    "PATCH /api/v1/organization/webhooks/{webhook_id}": (("admin.webhooks.manage",), True),
    "DELETE /api/v1/organization/webhooks/{webhook_id}": (("admin.webhooks.manage",), True),
    "POST /api/v1/organization/webhooks/{webhook_id}/secret": (("admin.webhooks.manage",), True),
    "POST /api/v1/organization/webhooks/{webhook_id}/test": (("admin.webhooks.manage",), False),
    "GET /api/v1/organization/webhooks/{webhook_id}/deliveries": (
        ("admin.webhooks.manage",),
        False,
    ),
    "POST /api/v1/organization/webhooks/{webhook_id}/deliveries/{delivery_id}/again": (
        ("admin.webhooks.manage",),
        False,
    ),
    "GET /api/v1/organization/api-keys": (("admin.api_keys.manage",), False),
    "GET /api/v1/organization/api-keys/scopes": (("admin.api_keys.manage",), False),
    "POST /api/v1/organization/api-keys": (("admin.api_keys.manage",), True),
    "DELETE /api/v1/organization/api-keys/{key_id}": (("admin.api_keys.manage",), False),
    # D5-4c SP-22: platform health and security settings.
    "GET /api/v1/platform/health": (("platform.health.view",), False),
    "GET /api/v1/platform/security": (("platform.security.manage",), False),
    # D5-4b SP-22: branding.
    "GET /api/v1/organization/branding": (("admin.branding.manage",), False),
    "PUT /api/v1/organization/branding": (("admin.branding.manage",), False),
    # Q84: candidates side by side; its CSV also needs reports.export (checked inside).
    "GET /api/v1/jobs/{job_id}/comparison": (("candidates.view",), False),
    "GET /api/v1/jobs/{job_id}/comparison/export": (("candidates.view",), True),
    # Q102: past candidates who agreed to be kept for future jobs (ADR-0144).
    "GET /api/v1/jobs/{job_id}/past-candidates": (("candidates.manage",), False),
    "POST /api/v1/jobs/{job_id}/past-candidates/invite": (("candidates.manage",), False),
    "POST /api/v1/jobs/{job_id}/past-candidates/add": (("candidates.manage",), False),
    # Q95: protected details, as figures about groups only (ADR-0143).
    "GET /api/v1/organization/protected-details": (("admin.organization.manage",), False),
    "PUT /api/v1/organization/protected-details": (("admin.organization.manage",), True),
    "GET /api/v1/analytics/group-figures": (("admin.organization.manage",), False),
    "GET /api/v1/analytics/group-figures/audit": (("admin.organization.manage",), True),
    "GET /api/v1/organization/careers": (("admin.organization.manage",), False),
    "PUT /api/v1/organization/careers": (("admin.organization.manage",), False),
    "GET /api/v1/jobs/{job_id}/posting": (("jobs.view",), False),
    "PUT /api/v1/jobs/{job_id}/posting": (("jobs.create",), False),
    "GET /api/v1/applications/{application_id}/sent-forms": (("candidates.view",), False),
    "PUT /api/v1/organization/branding/logo": (("admin.branding.manage",), False),
    "DELETE /api/v1/organization/branding/logo": (("admin.branding.manage",), False),
    # D4-1 SP-19: two-step sign-in, and who must use it.
    "GET /api/v1/auth/mfa": (("account.manage",), False),
    "GET /api/v1/auth/passkeys": (("account.manage",), False),
    "POST /api/v1/auth/passkeys/registration/options": (("account.manage",), True),
    "POST /api/v1/auth/passkeys": (("account.manage",), True),
    "PATCH /api/v1/auth/passkeys/{passkey_id}": (("account.manage",), False),
    "DELETE /api/v1/auth/passkeys/{passkey_id}": (("account.manage",), True),
    "POST /api/v1/auth/mfa/totp": (("account.manage",), True),
    "POST /api/v1/auth/mfa/totp/confirm": (("account.manage",), False),
    "DELETE /api/v1/auth/mfa/totp": (("account.manage",), True),
    "POST /api/v1/auth/mfa/recovery-codes": (("account.manage",), True),
    "GET /api/v1/organization/security": (("admin.security.manage",), False),
    "PUT /api/v1/organization/security": (("admin.security.manage",), True),
    "GET /api/v1/organization/sso": (("admin.security.manage",), False),
    "PUT /api/v1/organization/sso/connection": (("admin.security.manage",), True),
    "DELETE /api/v1/organization/sso/connection": (("admin.security.manage",), True),
    "POST /api/v1/organization/sso/domains": (("admin.security.manage",), True),
    "POST /api/v1/organization/sso/domains/{domain_id}/verify": (
        ("admin.security.manage",),
        False,
    ),
    "DELETE /api/v1/organization/sso/domains/{domain_id}": (("admin.security.manage",), True),
    "POST /api/v1/organization/scim/token": (("admin.security.manage",), True),
    "DELETE /api/v1/organization/scim/token": (("admin.security.manage",), False),
    # D5-4a SP-22: the audit-log viewer.
    "GET /api/v1/audit-logs": (("admin.audit.view",), False),
    "GET /api/v1/audit-logs/verify": (("admin.audit.view",), False),
    "GET /api/v1/audit-logs/export": (("admin.audit.view",), False),
    "GET /api/v1/platform/audit-logs": (("platform.audit.view",), False),
    "GET /api/v1/platform/audit-logs/verify": (("platform.audit.view",), False),
    "GET /api/v1/platform/audit-logs/export": (("platform.audit.view",), False),
    # D5-3 SP-22: AI configuration, usage and quotas.
    "GET /api/v1/organization/ai": (("admin.ai.manage",), False),
    "PUT /api/v1/organization/ai": (("admin.ai.manage",), False),
    "GET /api/v1/organization/usage": (("admin.usage.view",), False),
    "GET /api/v1/interviews/{interview_id}/cost": (("admin.usage.view",), False),
    "GET /api/v1/organization/costs": (("admin.usage.view",), False),
    "GET /api/v1/organization/costs/export": (("admin.usage.view",), False),
    "PUT /api/v1/organization/costs/currency": (("admin.ai.manage",), False),
    "GET /api/v1/platform/ai": (("platform.ai.manage",), False),
    "GET /api/v1/platform/organizations/{organization_id}/quotas": (
        ("platform.organizations.manage",),
        False,
    ),
    "PUT /api/v1/platform/organizations/{organization_id}/quotas": (
        ("platform.organizations.manage",),
        False,
    ),
    "GET /api/v1/organization/candidate-access": (("admin.organization.manage",), False),
    "PUT /api/v1/organization/candidate-access": (("admin.organization.manage",), False),
    "GET /api/v1/platform/desktop-releases": (("platform.desktop_releases.manage",), False),
    "POST /api/v1/platform/desktop-releases": (("platform.desktop_releases.manage",), True),
    "PATCH /api/v1/platform/desktop-releases/{release_id}": (
        ("platform.desktop_releases.manage",),
        True,
    ),
    "PUT /api/v1/platform/desktop-channels/{channel}": (
        ("platform.desktop_releases.manage",),
        True,
    ),
    "GET /api/v1/interviews/{interview_id}/evaluation": (("reports.interview.view",), False),
    "GET /api/v1/interviews/{interview_id}/evaluation/questions/{question_id}": (
        ("reports.interview.view",),
        False,
    ),
    "PUT /api/v1/interviews/{interview_id}/questions/{question_id}/human-scores": (
        ("reports.interview.view",),
        False,
    ),
    "GET /api/v1/interviews/{interview_id}/human-scores": (("reports.interview.view",), False),
    "GET /api/v1/evaluation/calibration": (("reports.analytics.view",), False),
    # Blind scoring and human agreement (ADR-0107).
    "POST /api/v1/interviews/{interview_id}/score-sheets": (("reports.interview.view",), False),
    "GET /api/v1/interviews/{interview_id}/score-sheets": (("reports.interview.view",), False),
    "GET /api/v1/interviews/{interview_id}/score-sheets/mine": (
        ("reports.interview.view",),
        False,
    ),
    "POST /api/v1/interviews/{interview_id}/score-sheets/mine/submit": (
        ("reports.interview.view",),
        False,
    ),
    "DELETE /api/v1/interviews/{interview_id}/score-sheets/{sheet_id}": (
        ("reports.interview.view",),
        False,
    ),
    "GET /api/v1/evaluation/score-sheets": (("reports.interview.view",), False),
    "GET /api/v1/evaluation/agreement": (("reports.analytics.view",), False),
    "GET /api/v1/interviews/{interview_id}/evaluation/reruns": (("admin.ai.manage",), False),
    "POST /api/v1/interviews/{interview_id}/evaluation/rerun": (("admin.ai.manage",), False),
    "GET /api/v1/candidate-requests": (("candidates.requests.view",), False),
    "PATCH /api/v1/candidate-requests/{request_id}": (("candidates.requests.manage",), False),
    # SP-17: reports, review and Candidate 360.
    "GET /api/v1/interviews/{interview_id}/reports/interview": (
        ("reports.interview.view",),
        False,
    ),
    # C8-7: the dashboard's analytics; its integrity part also needs reports.proctoring.view.
    "GET /api/v1/interviews/{interview_id}/analytics": (("reports.interview.view",), False),
    "GET /api/v1/interviews/{interview_id}/reports/proctoring": (
        ("reports.proctoring.view",),
        False,
    ),
    "GET /api/v1/interviews/{interview_id}/reports/coding": (("reports.interview.view",), False),
    "GET /api/v1/candidates/{candidate_id}/report": (("reports.candidate.view",), False),
    "POST /api/v1/report-exports": (("reports.export",), False),
    "GET /api/v1/report-exports": (("reports.export",), False),
    "GET /api/v1/report-exports/{export_id}/download": (("reports.export",), False),
    "GET /api/v1/interviews/{interview_id}/candidate-report": (
        ("reports.candidate.view",),
        False,
    ),
    "PUT /api/v1/interviews/{interview_id}/candidate-report": (("reports.release",), False),
    "POST /api/v1/interviews/{interview_id}/candidate-report/approve": (
        ("reports.release",),
        False,
    ),
    "POST /api/v1/interviews/{interview_id}/candidate-report/withdraw": (
        ("reports.release",),
        False,
    ),
    "GET /api/v1/organization/candidate-report": (("reports.view",), False),
    "PUT /api/v1/organization/candidate-report": (("admin.organization.manage",), False),
    "GET /api/v1/interviews/{interview_id}/review/media": (("reports.interview.view",), False),
    "GET /api/v1/interviews/{interview_id}/notes": (("reports.interview.view",), False),
    "POST /api/v1/interviews/{interview_id}/notes": (("reports.interview.view",), False),
    "GET /api/v1/candidates/{candidate_id}/notes": (("candidates.view",), False),
    "POST /api/v1/candidates/{candidate_id}/notes": (("candidates.view",), False),
    "GET /api/v1/interviews/{interview_id}/scores": (("reports.interview.view",), False),
    "POST /api/v1/interviews/{interview_id}/score-changes": (
        ("reports.score.modify",),
        False,
    ),
    "GET /api/v1/jobs/{job_id}/rounds": (("jobs.view",), False),
    "PUT /api/v1/jobs/{job_id}/rounds": (("jobs.create",), False),
    "POST /api/v1/jobs/{job_id}/rounds/moves": (("candidates.manage",), False),
    "GET /api/v1/applications/{application_id}/rounds": (("candidates.view",), False),
    "POST /api/v1/applications/{application_id}/rounds/notes": (("candidates.view",), False),
    "GET /api/v1/hiring-rounds/defaults": (("jobs.view",), False),
    "PUT /api/v1/hiring-rounds/defaults": (("admin.organization.manage",), False),
    "GET /api/v1/applications/{application_id}/hiring": (("candidates.view",), False),
    "POST /api/v1/applications/{application_id}/hiring-status": (
        ("candidates.manage",),
        False,
    ),
    "POST /api/v1/applications/{application_id}/hiring-inputs": (("hiring.input",), False),
    "PUT /api/v1/applications/{application_id}/outcome": (("candidates.manage",), False),
    "GET /api/v1/reviews/pending": (("reports.interview.view",), False),
    "GET /api/v1/pipeline": (("candidates.view",), False),
    "GET /api/v1/candidates/{candidate_id}/360": (("candidates.view",), False),
    "GET /api/v1/candidates/{candidate_id}/timeline": (("candidates.view",), False),
    "GET /api/v1/message-templates": (("candidates.manage",), False),
    "POST /api/v1/message-templates": (("candidates.manage",), False),
    "PUT /api/v1/message-templates/{template_id}": (("candidates.manage",), False),
    "GET /api/v1/message-templates/{template_id}/versions": (("candidates.manage",), False),
    "DELETE /api/v1/message-templates/{template_id}": (("candidates.manage",), False),
    "POST /api/v1/messages/preview": (("candidates.manage",), False),
    "POST /api/v1/messages": (("candidates.manage",), False),
    "GET /api/v1/messages/{batch_id}": (("candidates.view",), False),
    "POST /api/v1/messages/{batch_id}/cancel": (("candidates.manage",), False),
    "GET /api/v1/jobs/{job_id}/messages": (("candidates.view",), False),
    "GET /api/v1/jobs/{job_id}/not-told": (("candidates.view",), False),
    "GET /api/v1/applications/{application_id}/emails": (("candidates.view",), False),
    "PUT /api/v1/applications/{application_id}/emails/address": (("candidates.manage",), False),
    "POST /api/v1/applications/{application_id}/emails/retry-address": (
        ("candidates.manage",),
        False,
    ),
}


def test_every_guard_is_the_one_written_down() -> None:
    actual = {
        route_id(route): (route.requirement.permissions, route.requirement.step_up)
        for route in GUARDED
        if route.requirement is not None
    }
    assert actual == EXPECTED


def test_every_route_is_guarded_or_listed_as_unguarded() -> None:
    unclassified = [
        route_id(route)
        for route in ROUTES
        if (route.requirement is None) == (route_id(route) not in UNGUARDED)
    ]
    assert unclassified == [], "guard these routes, or list them in UNGUARDED with a reason"
    stale = set(UNGUARDED) - {route_id(route) for route in ROUTES}
    assert stale == set(), "UNGUARDED lists routes that no longer exist"


@dataclass(frozen=True)
class Caller:
    role: str
    token: str
    csrf: str


@pytest.fixture
async def callers(
    app_db: Database, valkey: Redis, make_organization, make_user
) -> AsyncIterator[tuple[FastAPI, list[Caller]]]:
    """An app, and a stepped-up session for each role (so step-up never hides a 403)."""
    app = create_app(SETTINGS, db=app_db, redis=valkey, identity=IDENTITY)
    acme = await make_organization("Acme")
    callers: list[Caller] = []
    now = datetime.now(UTC)
    for role in ROLES:
        organization = PLATFORM_ORGANIZATION_ID if role == "super_admin" else acme
        user = await make_user(organization, roles=[role])
        async with app_db.tenant(organization) as session:
            token, csrf, row = await create_session(
                session,
                user_id=user,
                organization_id=organization,
                ip=None,
                user_agent=None,
                settings=IDENTITY,
                now=now,
            )
            row.stepped_up_at = now
        callers.append(Caller(role, token, csrf))
    yield app, callers


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda _: str(uuid7()), path)


async def call(app: FastAPI, route: ApiRoute, caller: Caller | None) -> tuple[int, str | None]:
    headers = {"Origin": ORIGIN, "Idempotency-Key": f"matrix-{uuid7()}"}
    cookies: dict[str, str] = {}
    if caller is not None:
        headers["X-CSRF-Token"] = caller.csrf
        cookies = {SESSION_COOKIE: caller.token, CSRF_COOKIE: caller.csrf}
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url=ORIGIN,
        headers=headers,
        cookies=cookies,
    ) as client:
        body = {"json": {}} if route.method in {"POST", "PUT", "PATCH"} else {}
        answer = await client.request(route.method, concrete(route.path), **body)
    code = answer.json().get("code") if answer.content and answer.status_code >= 400 else None
    return answer.status_code, code


@pytest.mark.db
@pytest.mark.parametrize("route", GUARDED, ids=route_id)
async def test_every_guarded_route_for_every_role(
    route: ApiRoute, callers: tuple[FastAPI, list[Caller]]
) -> None:
    app, people = callers
    assert route.requirement is not None
    wrong: list[str] = []
    for caller in people:
        allowed = any(p in permissions_for([caller.role]) for p in route.requirement.permissions)
        status, code = await call(app, route, caller)
        refused = status == 403 and code == "forbidden"
        if allowed == refused:
            wrong.append(f"{caller.role}: {status} {code} (allowed={allowed})")
    assert wrong == []


@pytest.mark.db
@pytest.mark.parametrize("route", GUARDED, ids=route_id)
async def test_every_guarded_route_needs_a_session(
    route: ApiRoute, callers: tuple[FastAPI, list[Caller]]
) -> None:
    app, _ = callers
    assert await call(app, route, None) == (401, "unauthenticated")
