import type catalogue from "../../messages/en-IN.json";
import type { Permission } from "./permissions";

/**
 * Every guarded page on the recruiter host (PRD §7, master plan §6.2): the permission it needs,
 * its title in the `routes` message namespace, and the sub-project that fills it. The navigation,
 * the command palette, the proxy guard and each page's own check all read this list; a test keeps
 * it in step with the pages on disk.
 */

export type Section =
  | "jobs"
  | "candidates"
  | "interviews"
  | "evaluation"
  | "requests"
  | "analytics"
  | "notifications"
  | "account"
  | "admin"
  | "settings"
  | "platform";

/** The parts of the Settings area, in the order its list shows them. */
export const SETTINGS_GROUPS = ["organization", "hiring", "data", "connections"] as const;
export type SettingsGroup = (typeof SETTINGS_GROUPS)[number];

export type RouteTitleKey = keyof (typeof catalogue)["routes"];

export interface RouteEntry {
  path: string;
  permission: Permission;
  section: Section;
  titleKey: RouteTitleKey;
  owner: string;
  /** Shown in the sidebar, in this list's order. */
  nav?: true;
  /** A page about one record ("/jobs/[id]"): guarded, but reached from its list, never listed. */
  detail?: true;
  /** A settings page's part of the area. */
  group?: SettingsGroup;
}

// Keeps each entry's literal path (for RoutePath) while checking it against RouteEntry.
function route<const Entry extends RouteEntry>(entry: Entry): Entry & RouteEntry {
  return entry;
}

export const ROUTES = [
  route({
    path: "/jobs",
    permission: "jobs.view",
    section: "jobs",
    titleKey: "jobs",
    owner: "SP-04",
    nav: true,
  }),
  route({
    path: "/jobs/[id]",
    permission: "jobs.view",
    section: "jobs",
    titleKey: "jobsDetail",
    owner: "SP-04",
    detail: true,
  }),
  // Two to four of a job's candidates side by side (audit Q84), from the ranking.
  route({
    path: "/jobs/[id]/compare",
    permission: "candidates.view",
    section: "jobs",
    titleKey: "jobsCompare",
    owner: "SP-05",
    detail: true,
  }),
  // People who applied before and agreed to be kept for future jobs (ADR-0144).
  route({
    path: "/jobs/[id]/past-candidates",
    permission: "candidates.manage",
    section: "jobs",
    titleKey: "jobsPastCandidates",
    owner: "SP-05",
    detail: true,
  }),
  // Reached from the search at the top of the sidebar, and Ctrl K.
  route({
    path: "/candidates",
    permission: "candidates.view",
    section: "candidates",
    titleKey: "candidates",
    owner: "SP-04",
  }),
  route({
    path: "/interviews",
    permission: "interviews.view",
    section: "interviews",
    titleKey: "interviews",
    owner: "SP-07",
    nav: true,
  }),
  route({
    path: "/interviews/[id]/questions",
    permission: "interviews.view",
    section: "interviews",
    titleKey: "interviewQuestions",
    owner: "SP-06",
    detail: true,
  }),
  route({
    path: "/evaluation",
    permission: "reports.interview.view",
    section: "evaluation",
    titleKey: "evaluation",
    owner: "SP-17",
    nav: true,
  }),
  // What candidates ask for in the portal (ADR-0022): another time, their data, an adjustment.
  route({
    path: "/requests",
    permission: "candidates.requests.view",
    section: "requests",
    titleKey: "candidateRequests",
    owner: "SP-07b",
    nav: true,
  }),
  route({
    path: "/analytics",
    permission: "reports.analytics.view",
    section: "analytics",
    titleKey: "analytics",
    owner: "SP-21",
    nav: true,
  }),
  // Reached from the bell on every page (ADR-0152).
  route({
    path: "/notifications",
    permission: "notifications.view",
    section: "notifications",
    titleKey: "notifications",
    owner: "SP-18",
  }),
  route({
    path: "/notifications/settings",
    permission: "notifications.view",
    section: "notifications",
    titleKey: "notificationSettings",
    owner: "SP-18",
  }),
  route({
    path: "/account",
    permission: "account.manage",
    section: "account",
    titleKey: "account",
    owner: "SP-02a",
  }),
  route({
    path: "/recruiters",
    permission: "admin.users.manage",
    section: "admin",
    titleKey: "recruiters",
    owner: "SP-02",
    nav: true,
  }),
  route({
    path: "/recruiters/[id]",
    permission: "admin.users.manage",
    section: "admin",
    titleKey: "recruitersDetail",
    owner: "SP-02",
    detail: true,
  }),
  // The organisation's settings (C9, ADR-0126). A page joins the area with an entry here, a hint
  // in `routeHints`, an icon in section-index.ts and a page that calls `guardedPage`.
  route({
    path: "/settings",
    permission: "admin.organization.manage",
    section: "settings",
    titleKey: "settings",
    owner: "SP-02",
    nav: true,
  }),
  route({
    path: "/settings/organization",
    permission: "admin.organization.manage",
    section: "settings",
    titleKey: "settingsOrganization",
    owner: "SP-02",
    group: "organization",
  }),
  route({
    path: "/settings/branding",
    permission: "admin.branding.manage",
    section: "settings",
    titleKey: "settingsBranding",
    owner: "SP-22",
    group: "organization",
  }),
  route({
    path: "/settings/careers",
    permission: "admin.organization.manage",
    section: "settings",
    titleKey: "settingsCareers",
    owner: "SP-04",
    group: "hiring",
  }),
  // What candidates may choose to say of themselves, for figures about fairness (ADR-0143).
  route({
    path: "/settings/protected-details",
    permission: "admin.organization.manage",
    section: "settings",
    titleKey: "settingsProtectedDetails",
    owner: "SP-22",
    group: "data",
  }),
  route({
    path: "/settings/security",
    permission: "admin.security.manage",
    section: "settings",
    titleKey: "settingsSecurity",
    owner: "SP-19",
    group: "organization",
  }),
  route({
    path: "/settings/usage",
    permission: "admin.usage.view",
    section: "settings",
    titleKey: "settingsUsage",
    owner: "SP-22",
    group: "organization",
  }),
  route({
    path: "/settings/interviews",
    permission: "admin.organization.manage",
    section: "settings",
    titleKey: "settingsInterviews",
    owner: "SP-06",
    group: "hiring",
  }),
  route({
    path: "/settings/briefing",
    permission: "admin.organization.manage",
    section: "settings",
    titleKey: "settingsBriefing",
    owner: "SP-07",
    group: "hiring",
  }),
  route({
    path: "/settings/ranking",
    permission: "admin.organization.manage",
    section: "settings",
    titleKey: "settingsRanking",
    owner: "SP-05",
    group: "hiring",
  }),
  route({
    path: "/settings/rounds",
    permission: "admin.organization.manage",
    section: "settings",
    titleKey: "settingsRounds",
    owner: "SP-04",
    group: "hiring",
  }),
  route({
    path: "/settings/proctoring",
    permission: "admin.proctoring.manage",
    section: "settings",
    titleKey: "settingsProctoring",
    owner: "SP-22",
    group: "hiring",
  }),
  route({
    path: "/settings/candidate-feedback",
    permission: "admin.organization.manage",
    section: "settings",
    titleKey: "settingsCandidateFeedback",
    owner: "SP-17",
    group: "hiring",
  }),
  route({
    path: "/settings/emails",
    permission: "candidates.manage",
    section: "settings",
    titleKey: "settingsEmails",
    owner: "SP-05",
    group: "hiring",
  }),
  route({
    path: "/settings/email-domain",
    permission: "admin.organization.manage",
    section: "settings",
    titleKey: "settingsEmailDomain",
    owner: "SP-22",
    group: "connections",
  }),
  route({
    path: "/settings/scoring",
    permission: "reports.analytics.view",
    section: "settings",
    titleKey: "settingsScoring",
    owner: "SP-10",
    group: "hiring",
  }),
  route({
    path: "/settings/retention",
    permission: "admin.retention.manage",
    section: "settings",
    titleKey: "settingsRetention",
    owner: "SP-22",
    group: "data",
  }),
  route({
    path: "/settings/audit",
    permission: "admin.audit.view",
    section: "settings",
    titleKey: "settingsAudit",
    owner: "SP-22",
    group: "data",
  }),
  route({
    path: "/settings/integrations",
    permission: "admin.integrations.manage",
    section: "settings",
    titleKey: "settingsIntegrations",
    owner: "SP-20",
    group: "connections",
  }),
  route({
    path: "/settings/text-messages",
    permission: "admin.integrations.manage",
    section: "settings",
    titleKey: "settingsTexts",
    owner: "SP-18",
    group: "connections",
  }),
  route({
    path: "/settings/api-keys",
    permission: "admin.api_keys.manage",
    section: "settings",
    titleKey: "settingsApiKeys",
    owner: "SP-20",
    group: "connections",
  }),
  route({
    path: "/settings/webhooks",
    permission: "admin.webhooks.manage",
    section: "settings",
    titleKey: "settingsWebhooks",
    owner: "SP-18",
    group: "connections",
  }),
  route({
    path: "/platform",
    permission: "platform.view",
    section: "platform",
    titleKey: "platform",
    owner: "SP-22",
    nav: true,
  }),
  route({
    path: "/platform/organizations",
    permission: "platform.organizations.manage",
    section: "platform",
    titleKey: "platformOrganizations",
    owner: "SP-02",
  }),
  route({
    path: "/platform/ai",
    permission: "platform.ai.manage",
    section: "platform",
    titleKey: "platformAi",
    owner: "SP-22",
  }),
  route({
    path: "/platform/security",
    permission: "platform.security.manage",
    section: "platform",
    titleKey: "platformSecurity",
    owner: "SP-22",
  }),
  route({
    path: "/platform/app-catalog",
    permission: "platform.app_catalog.manage",
    section: "platform",
    titleKey: "platformAppCatalog",
    owner: "SP-22",
  }),
  route({
    path: "/platform/desktop-releases",
    permission: "platform.desktop_releases.manage",
    section: "platform",
    titleKey: "platformDesktopReleases",
    owner: "SP-07",
  }),
  route({
    path: "/platform/audit",
    permission: "platform.audit.view",
    section: "platform",
    titleKey: "platformAudit",
    owner: "SP-22",
  }),
  route({
    path: "/platform/health",
    permission: "platform.health.view",
    section: "platform",
    titleKey: "platformHealth",
    owner: "SP-22",
  }),
];

export type ManifestRoute = (typeof ROUTES)[number];
export type RoutePath = ManifestRoute["path"];

/** The entry that guards a path: its own, or its closest listed ancestor's (detail pages). */
export function routeFor(pathname: string): ManifestRoute | undefined {
  const parts = pathname.split("/");
  let match: ManifestRoute | undefined;
  let best: number[] = [];
  for (const entry of ROUTES) {
    const closeness = coverage(entry.path.split("/"), parts);
    if (closeness && (!match || closer(closeness, best))) {
      match = entry;
      best = closeness;
    }
  }
  return match;
}

/** How a path covers another, part by part: 2 for the same word, 1 for a record's id ("[id]"). */
function coverage(own: readonly string[], parts: readonly string[]): number[] | null {
  if (own.length > parts.length) return null;
  const found = own.map((part, at) => {
    if (part === parts[at]) return 2;
    return part.startsWith("[") && parts[at] ? 1 : 0;
  });
  return found.includes(0) ? null : found;
}

/** The longer one; of two as long, the one with a word where the other has an id. */
function closer(one: readonly number[], other: readonly number[]): boolean {
  if (one.length !== other.length) return one.length > other.length;
  const at = one.findIndex((value, index) => value !== other[index]);
  return at >= 0 && (one[at] ?? 0) > (other[at] ?? 0);
}

export function routeAt(path: RoutePath): ManifestRoute {
  const entry = ROUTES.find((candidate) => candidate.path === path);
  if (!entry) throw new Error(`no route ${path}`);
  return entry;
}
