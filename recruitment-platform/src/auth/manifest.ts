import type catalogue from "../../messages/en-IN.json";
import type { Permission } from "./permissions";

/**
 * Every guarded page on the recruiter host (PRD §7, master plan §6.2): the permission it needs,
 * its title in the `routes` message namespace, and the sub-project that fills it. The navigation,
 * the command palette, the proxy guard and each page's own check all read this list; a test keeps
 * it in step with the pages on disk.
 */

export type Section = "jobs" | "interviews" | "account" | "admin" | "platform";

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
    path: "/jobs/new",
    permission: "jobs.create",
    section: "jobs",
    titleKey: "jobsNew",
    owner: "SP-04",
  }),
  route({
    path: "/jobs/[id]",
    permission: "jobs.view",
    section: "jobs",
    titleKey: "jobsDetail",
    owner: "SP-04",
    detail: true,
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
    path: "/interviews/[id]",
    permission: "interviews.view",
    section: "interviews",
    titleKey: "interviewsDetail",
    owner: "SP-07",
    detail: true,
  }),
  route({
    path: "/interviews/[id]/review",
    permission: "reports.interview.view",
    section: "interviews",
    titleKey: "interviewsReview",
    owner: "SP-17",
    detail: true,
  }),
  route({
    path: "/interviews/templates",
    permission: "interviews.templates.view",
    section: "interviews",
    titleKey: "interviewTemplates",
    owner: "SP-06",
  }),
  route({
    path: "/interviews/templates/new",
    permission: "interviews.templates.manage",
    section: "interviews",
    titleKey: "interviewTemplatesNew",
    owner: "SP-06",
  }),
  route({
    path: "/interviews/templates/[id]",
    permission: "interviews.templates.view",
    section: "interviews",
    titleKey: "interviewTemplatesDetail",
    owner: "SP-06",
    detail: true,
  }),
  route({
    path: "/account",
    permission: "account.manage",
    section: "account",
    titleKey: "account",
    owner: "SP-02a",
  }),
  route({
    path: "/admin/users",
    permission: "admin.users.manage",
    section: "admin",
    titleKey: "adminUsers",
    owner: "SP-02",
    nav: true,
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
  let match: ManifestRoute | undefined;
  for (const entry of ROUTES) {
    const covers = pathname === entry.path || pathname.startsWith(`${entry.path}/`);
    if (covers && (!match || entry.path.length > match.path.length)) match = entry;
  }
  return match;
}

export function routeAt(path: RoutePath): ManifestRoute {
  const entry = ROUTES.find((candidate) => candidate.path === path);
  if (!entry) throw new Error(`no route ${path}`);
  return entry;
}
