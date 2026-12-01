import { Button, EmptyState } from "@hirevion/ui";
import { Building } from "lucide-react";
import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { AiPanel, UsagePanel } from "@/admin/ai/ai-panel";
import { ApiKeysPanel } from "@/admin/api-keys/api-keys-panel";
import { AuditLogPanel } from "@/admin/audit/audit-log-panel";
import { BrandingPanel } from "@/admin/branding/branding-panel";
import { AdminDevNotice } from "@/admin/dev-notice";
import { IntegrationsPanel } from "@/admin/integrations/integrations-panel";
import { InterviewDefaultsCard } from "@/interviews/defaults-card";
import type { PageBodyProps } from "@/page/bodies";
import { PlatformAiPanel } from "@/platform/ai/platform-ai-panel";
import { CatalogPanel } from "@/platform/app-catalog/catalog-panel";
import { ReleasesPanel } from "@/platform/desktop-releases/releases-panel";
import { HealthPanel, SecurityPanel } from "@/platform/health/health-panel";
import { OrganizationsPanel } from "@/platform/organizations/organizations-panel";
import { ScreeningDefaults } from "@/screening/settings-form";
import { CandidateAccessCard } from "./organization/candidate-access-card";
import { CandidateReportCard } from "./organization/candidate-report-card";
import { InterviewBriefingCard } from "./organization/interview-briefing-card";
import { OrganizationForm } from "./organization/organization-form";
import { ProctoringPanel } from "./proctoring/proctoring-panel";
import { RetentionPanel } from "./retention/retention-panel";
import { RolesPanel } from "./roles/roles-panel";
import { DepartmentsPanel } from "./structure/departments-panel";
import { TeamsPanel } from "./structure/teams-panel";
import { UsersTable } from "./users/users-table";

/** The administration and platform pages' bodies (SP-02b). Development sessions have no
 * account behind them, so they see a notice instead. */

/** The organisation's ATS integrations (D6-2 SP-20). */
export async function IntegrationsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <IntegrationsPanel />;
}

/** The organisation's API keys (D6-1 SP-20). */
export async function ApiKeysBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <ApiKeysPanel />;
}

/** The platform's health (D5-4c SP-22). */
export async function PlatformHealthBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <HealthPanel />;
}

/** What the deployment enforces (D5-4c SP-22). */
export async function PlatformSecurityBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <SecurityPanel />;
}

/** The organisation's branding (D5-4b SP-22). */
export async function BrandingBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <BrandingPanel />;
}

/** The organisation's audit log (D5-4a SP-22). */
export async function AuditLogsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <AuditLogPanel />;
}

/** The platform's audit log, or any organisation's (D5-4a SP-22). */
export async function PlatformAuditBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <AuditLogPanel platform />;
}

/** AI configuration, usage and budget (D5-3 SP-22). */
export async function AiBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <AiPanel />;
}

/** The organisation's usage against its quotas (D5-3 SP-22). */
export async function UsageBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <UsagePanel />;
}

/** What every organisation's AI calls run on (D5-3 SP-22). */
export async function PlatformAiBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <PlatformAiPanel />;
}

/** The proctoring policy editor (D5-2 SP-22). */
export async function ProctoringBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <ProctoringPanel />;
}

/** The platform's app catalogue (D5-2 SP-22). */
export async function AppCatalogBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <CatalogPanel />;
}

/** Retention and legal holds (D5-1 SP-22). */
export async function RetentionBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <RetentionPanel />;
}

export async function UsersBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <UsersTable />;
}

export async function RolesBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <RolesPanel held={session.permissions} />;
}

export async function OrganizationBody({ session }: PageBodyProps) {
  if (session.source === "dev") return <AdminDevNotice />;
  if (session.organization === null) {
    // Super admins belong to the platform itself, which has no profile.
    const t = await getTranslations("admin.organization");
    return (
      <EmptyState
        icon={<Building />}
        title={t("platformTitle")}
        description={t("platformBody")}
        action={
          <Button asChild variant="secondary">
            <Link href="/platform/organizations">{t("platformLink")}</Link>
          </Button>
        }
      />
    );
  }
  return (
    <div className="grid gap-6">
      <OrganizationForm />
      <CandidateAccessCard />
      <InterviewBriefingCard />
      <CandidateReportCard />
      <ScreeningDefaults />
      <InterviewDefaultsCard />
    </div>
  );
}

export async function DepartmentsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <DepartmentsPanel />;
}

export async function TeamsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <TeamsPanel />;
}

export async function PlatformOrganizationsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <OrganizationsPanel />;
}

export async function DesktopReleasesBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <ReleasesPanel />;
}
