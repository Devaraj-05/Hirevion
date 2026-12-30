import type { ComponentType } from "react";
import { AuditLogPanel } from "@/admin/audit/audit-log-panel";
import { AdminDevNotice } from "@/admin/dev-notice";
import { can } from "@/auth/permissions";
import { EmailTexts } from "@/messages/email-texts";
import type { PageBodyProps } from "@/page/bodies";
import { ApiKeysSettings } from "./api-keys-settings";
import { BrandingSettings } from "./branding-settings";
import { BriefingSettings } from "./briefing-settings";
import { CandidateFeedbackSettings } from "./candidate-feedback-settings";
import { CareersSettings } from "./careers-settings";
import { EmailDomainSettings } from "./email-domain-settings";
import { IntegrationsSettings } from "./integrations-settings";
import { InterviewSettings } from "./interview-settings";
import { OrganizationSettings } from "./organization-settings";
import { ProctoringSettings } from "./proctoring-settings";
import { ProtectedDetailsSettings } from "./protected-details-settings";
import { RankingSettings } from "./ranking-settings";
import { RetentionSettings } from "./retention-settings";
import { RoundsSettings } from "./rounds-settings";
import { ScoringAgreement } from "./scoring-agreement";
import { SecuritySettings } from "./security-settings";
import { TextMessagesSettings } from "./text-messages-settings";
import { UsageSettings } from "./usage-settings";
import { WebhooksSettings } from "./webhooks-settings";

/** The settings pages' bodies (C9, ADR-0126). Development sessions have no account behind them, so
 * they see the notice instead. */
function body(Page: ComponentType) {
  return async function SettingsBody({ session }: PageBodyProps) {
    return session.source === "dev" ? <AdminDevNotice /> : <Page />;
  };
}

export const OrganizationSettingsBody = body(OrganizationSettings);
export const BrandingSettingsBody = body(BrandingSettings);
export const CareersSettingsBody = body(CareersSettings);
export const ProtectedDetailsSettingsBody = body(ProtectedDetailsSettings);
export const SecuritySettingsBody = body(SecuritySettings);
export const InterviewSettingsBody = body(InterviewSettings);
export const BriefingSettingsBody = body(BriefingSettings);
export const RankingSettingsBody = body(RankingSettings);
export const RoundsSettingsBody = body(RoundsSettings);
export const ProctoringSettingsBody = body(ProctoringSettings);
export const CandidateFeedbackSettingsBody = body(CandidateFeedbackSettings);
export const EmailTextsBody = body(EmailTexts);
export const EmailDomainSettingsBody = body(EmailDomainSettings);
export const ScoringSettingsBody = body(ScoringAgreement);
export const RetentionSettingsBody = body(RetentionSettings);
export const AuditSettingsBody = body(AuditLogPanel);
export const IntegrationsSettingsBody = body(IntegrationsSettings);
export const ApiKeysSettingsBody = body(ApiKeysSettings);
export const TextMessagesSettingsBody = body(TextMessagesSettings);
export const WebhooksSettingsBody = body(WebhooksSettings);

export async function UsageSettingsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? (
    <AdminDevNotice />
  ) : (
    <UsageSettings
      managesAi={can(session, "admin.ai.manage")}
      seesCosts={can(session, "admin.usage.view")}
    />
  );
}
