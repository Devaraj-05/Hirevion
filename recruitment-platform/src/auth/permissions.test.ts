import { describe, expect, it } from "vitest";
import { DEV_SESSIONS } from "./dev-sessions";
import { ROUTES, routeFor } from "./manifest";
import { can, type Permission, type Role } from "./permissions";

function opens(role: Role, path: string): boolean {
  const route = routeFor(path);
  if (!route) throw new Error(`no manifest entry for ${path}`);
  return can(DEV_SESSIONS[role], route.permission);
}

describe("the provisional role matrix (PRD §6; SP-02 makes it authoritative)", () => {
  it("lets only the super admin reach the platform pages", () => {
    expect(opens("super_admin", "/platform/organizations")).toBe(true);
    for (const role of ["org_admin", "recruiter", "hiring_manager", "interviewer"] as const) {
      expect(opens(role, "/platform/organizations")).toBe(false);
    }
  });

  it("lets organisation admins administer their organisation", () => {
    expect(opens("org_admin", "/recruiters")).toBe(true);
    expect(opens("org_admin", "/recruiters/0192-user")).toBe(true);
    expect(opens("recruiter", "/recruiters")).toBe(false);
  });

  it("gives recruiters the hiring work but not administration", () => {
    for (const path of ["/jobs", "/jobs/0192-job", "/interviews", "/evaluation"]) {
      expect(opens("recruiter", path)).toBe(true);
    }
    expect(opens("recruiter", "/recruiters")).toBe(false);
  });

  it("lets hiring managers view, not create", () => {
    for (const path of ["/jobs", "/interviews"]) {
      expect(opens("hiring_manager", path)).toBe(true);
    }
    // Upload job, on the Jobs page, needs `jobs.create`.
    expect(can(DEV_SESSIONS.hiring_manager, "jobs.create")).toBe(false);
    expect(can(DEV_SESSIONS.recruiter, "jobs.create")).toBe(true);
  });

  it("gives interviewers their interviews and interview reports only", () => {
    expect(opens("interviewer", "/interviews")).toBe(true);
    expect(opens("interviewer", "/evaluation")).toBe(true);
    for (const path of ["/jobs", "/recruiters"]) {
      expect(opens("interviewer", path)).toBe(false);
    }
  });

  it("refuses everything to a session without the permission", () => {
    const none = { ...DEV_SESSIONS.recruiter, permissions: [] as Permission[] };
    expect(can(none, "jobs.view")).toBe(false);
  });
});

describe("routeFor", () => {
  it("matches the longest prefix, so detail pages inherit their section", () => {
    expect(routeFor("/jobs/0192-some-job")?.path).toBe("/jobs/[id]");
    expect(routeFor("/jobs/0192-some-job/past-candidates")?.path).toBe(
      "/jobs/[id]/past-candidates",
    );
    expect(routeFor("/jobs/0192-some-job/compare/")?.path).toBe("/jobs/[id]/compare");
    expect(routeFor("/jobs/0192-some-job/no-such-page")?.path).toBe("/jobs/[id]");
    expect(routeFor("/jobs/")?.path).toBe("/jobs");
    expect(routeFor("/interviews/0192-some-interview")?.path).toBe("/interviews");
    expect(routeFor("/interviews/0192-some-interview/questions")?.path).toBe(
      "/interviews/[id]/questions",
    );
    // Neither one interview (C8-26) nor the templates (C8-25) have pages any more.
    expect(routeFor("/interviews/templates")?.path).toBe("/interviews");
  });

  it("knows nothing of public or unknown paths", () => {
    expect(routeFor("/login")).toBeUndefined();
    expect(routeFor("/forbidden")).toBeUndefined();
    expect(routeFor("/jobsx")).toBeUndefined();
  });

  it("lists the owner's pages in the navigation (2026-12-05), and the settings (C9)", () => {
    const sections = ROUTES.filter((route) => route.nav).map((route) => route.section);
    expect(sections).toEqual([
      "jobs",
      "interviews",
      "evaluation",
      "requests",
      "analytics",
      "admin",
      "settings",
      "platform",
    ]);
  });
});
