import { AuditLogPanel } from "@/admin/audit/audit-log-panel";
import { AdminDevNotice } from "@/admin/dev-notice";
import type { PageBodyProps } from "@/page/bodies";
import { PlatformAiPanel } from "@/platform/ai/platform-ai-panel";
import { CatalogPanel } from "@/platform/app-catalog/catalog-panel";
import { ReleasesPanel } from "@/platform/desktop-releases/releases-panel";
import { HealthPanel, SecurityPanel } from "@/platform/health/health-panel";
import { OrganizationsPanel } from "@/platform/organizations/organizations-panel";
import { UsersTable } from "./users/users-table";

/** The administration and platform pages' bodies (SP-02b). Development sessions have no
 * account behind them, so they see a notice instead. */

/** The platform's health (D5-4c SP-22). */
export async function PlatformHealthBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <HealthPanel />;
}

/** What the deployment enforces (D5-4c SP-22). */
export async function PlatformSecurityBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <SecurityPanel />;
}

/** The platform's audit log, or any organisation's (D5-4a SP-22). */
export async function PlatformAuditBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <AuditLogPanel platform />;
}

/** What every organisation's AI calls run on (D5-3 SP-22). */
export async function PlatformAiBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <PlatformAiPanel />;
}

/** The platform's app catalogue (D5-2 SP-22). */
export async function AppCatalogBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <CatalogPanel />;
}

export async function UsersBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <UsersTable />;
}

export async function PlatformOrganizationsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <OrganizationsPanel />;
}

export async function DesktopReleasesBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <ReleasesPanel />;
}
