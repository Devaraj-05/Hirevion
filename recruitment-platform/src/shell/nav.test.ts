import { describe, expect, it } from "vitest";
import { DEV_SESSIONS } from "@/auth/dev-sessions";
import { isActive, navRoutes } from "./nav";

describe("navRoutes", () => {
  it("gives a recruiter the job workflow, the candidates' requests and the figures", () => {
    expect(navRoutes(DEV_SESSIONS.recruiter).map((route) => route.path)).toEqual([
      "/jobs",
      "/interviews",
      "/evaluation",
      "/requests",
      "/analytics",
    ]);
  });

  it("adds the recruiters' management and the settings for the organisation's admin", () => {
    expect(navRoutes(DEV_SESSIONS.org_admin).map((route) => route.path)).toEqual([
      "/jobs",
      "/interviews",
      "/evaluation",
      "/requests",
      "/analytics",
      "/recruiters",
      "/settings",
    ]);
  });

  it("gives an interviewer only the interviews and their evaluations", () => {
    expect(navRoutes(DEV_SESSIONS.interviewer).map((route) => route.path)).toEqual([
      "/interviews",
      "/evaluation",
    ]);
  });
});

describe("isActive", () => {
  it("covers a section's own pages, not its look-alikes", () => {
    expect(isActive("/jobs", "/jobs")).toBe(true);
    expect(isActive("/jobs/0192-some-job", "/jobs")).toBe(true);
    expect(isActive("/jobsx", "/jobs")).toBe(false);
  });
});
