import {
  Activity,
  AppWindow,
  Archive,
  BarChart3,
  Building2,
  ClipboardCheck,
  FileText,
  Gauge,
  KeyRound,
  Lock,
  type LucideIcon,
  MonitorDown,
  Network,
  Palette,
  PlugZap,
  ScanEye,
  ScrollText,
  ShieldCheck,
  Sparkles,
  UserRound,
  Users,
  UsersRound,
  Webhook,
} from "lucide-react";
import type messages from "../../messages/en-IN.json";

/** A page a section index describes (`routeHints.<key>` in the messages). */
export type IndexedKey = keyof typeof messages.routeHints;

/**
 * The icon of each page a section index (Administration, Platform, Reports) links to; its
 * one-line description is `routeHints.<titleKey>` in the messages (C8-13).
 */
export const INDEX_ICONS: Record<IndexedKey, LucideIcon> = {
  adminOrganization: Building2,
  adminUsers: Users,
  adminRoles: ShieldCheck,
  adminTeams: UsersRound,
  adminDepartments: Network,
  adminAi: Sparkles,
  adminIntegrations: PlugZap,
  adminSecurity: Lock,
  adminProctoring: ScanEye,
  adminRetention: Archive,
  adminBranding: Palette,
  adminWebhooks: Webhook,
  adminApiKeys: KeyRound,
  adminUsage: Gauge,
  adminAuditLogs: ScrollText,
  platformOrganizations: Building2,
  platformAi: Sparkles,
  platformSecurity: Lock,
  platformAppCatalog: AppWindow,
  platformDesktopReleases: MonitorDown,
  platformAudit: ScrollText,
  platformHealth: Activity,
  reportsInterview: FileText,
  reportsProctoring: ScanEye,
  reportsCandidate: UserRound,
  reportsPending: ClipboardCheck,
  reportsAnalytics: BarChart3,
};

/** Whether a route is one the indexes describe (and so has an icon and a hint). */
export function indexed(key: string): key is IndexedKey {
  return Object.hasOwn(INDEX_ICONS, key);
}
