import { describe, expect, it } from "vitest";
import { DEV_SESSIONS } from "./dev-sessions";
import { homeFor } from "./home";
import type { Permission, Session } from "./permissions";

function withPermissions(...permissions: Permission[]): Session {
  return { ...DEV_SESSIONS.recruiter, roles: [], customRoles: ["Custom"], permissions };
}

describe("homeFor", () => {
  it("is Jobs for anyone who may see it", () => {
    expect(homeFor(DEV_SESSIONS.recruiter)).toBe("/jobs");
    expect(homeFor(DEV_SESSIONS.interviewer)).toBe("/interviews");
  });

  it("is otherwise the first page the session may open", () => {
    expect(homeFor(withPermissions("account.manage", "interviews.view"))).toBe("/interviews");
  });

  it("is the account page when nothing else is open", () => {
    expect(homeFor(withPermissions("account.manage"))).toBe("/account");
  });
});
