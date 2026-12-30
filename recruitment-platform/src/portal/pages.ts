/** The candidate portal's pages (master plan §6.3; SP-07b). */
export const PORTAL_PAGES = [
  { key: "status", path: "/" },
  { key: "applications", path: "/applications" },
  { key: "times", path: "/interviews/[id]/times" },
  { key: "login", path: "/login" },
  { key: "forgotPassword", path: "/forgot-password" },
  { key: "resetPassword", path: "/reset-password/[token]" },
  { key: "invitation", path: "/invitation/[token]" },
  { key: "download", path: "/download" },
  { key: "notices", path: "/notices" },
  { key: "policy", path: "/notices/[key]" },
  { key: "consent", path: "/consent" },
  { key: "futureJobs", path: "/future-jobs" },
  { key: "protectedDetails", path: "/protected-details" },
  { key: "report", path: "/report" },
  { key: "requests", path: "/requests" },
  { key: "emails", path: "/emails/[token]" },
  { key: "texts", path: "/text-messages" },
] as const;

export type PortalPageKey = (typeof PORTAL_PAGES)[number]["key"];
