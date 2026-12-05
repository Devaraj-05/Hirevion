import { describe, expect, it } from "vitest";
import { DEV_SESSIONS } from "@/auth/dev-sessions";
import { isActive, navRoutes } from "./nav";

describe("navRoutes", () => {
  it("gives a recruiter the job workflow and nothing else", () => {
    expect(navRoutes(DEV_SESSIONS.recruiter).map((route) => route.path)).toEqual([
      "/jobs",
      "/interviews",
    ]);
  });

  it("adds the recruiters' management for the organisation's admin", () => {
    expect(navRoutes(DEV_SESSIONS.org_admin).map((route) => route.path)).toEqual([
      "/jobs",
      "/interviews",
      "/admin/users",
    ]);
  });

  it("gives an interviewer only the interviews", () => {
    expect(navRoutes(DEV_SESSIONS.interviewer).map((route) => route.path)).toEqual(["/interviews"]);
  });
});

describe("isActive", () => {
  it("covers a section's own pages, not its look-alikes", () => {
    expect(isActive("/jobs", "/jobs")).toBe(true);
    expect(isActive("/jobs/0192-some-job", "/jobs")).toBe(true);
    expect(isActive("/jobsx", "/jobs")).toBe(false);
  });
});
