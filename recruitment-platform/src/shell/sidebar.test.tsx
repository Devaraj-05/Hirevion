import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DEV_SESSIONS } from "@/auth/dev-sessions";
import { resetNavigation } from "@/test/navigation";
import { renderWithIntl } from "@/test/render";
import { Sidebar } from "./sidebar";

function linkNames(): string[] {
  const nav = screen.getByRole("navigation", { name: "Main" });
  return within(nav)
    .getAllByRole("link")
    .map((link) => link.textContent ?? "");
}

describe("Sidebar", () => {
  it("lists the pages the session may open, in order", () => {
    resetNavigation();
    renderWithIntl(<Sidebar session={DEV_SESSIONS.recruiter} />);
    expect(linkNames()).toEqual([
      "Jobs",
      "Interviews",
      "Evaluation",
      "Candidate requests",
      "Analytics",
    ]);
  });

  it("shows the super admin the platform", () => {
    resetNavigation();
    renderWithIntl(<Sidebar session={DEV_SESSIONS.super_admin} />);
    expect(linkNames().at(-1)).toBe("Platform");
  });

  it("marks the current page, on the pages under it too", () => {
    resetNavigation("/jobs/0192-some-job");
    renderWithIntl(<Sidebar session={DEV_SESSIONS.recruiter} />);
    expect(screen.getByRole("link", { name: "Jobs" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Interviews" })).not.toHaveAttribute("aria-current");
  });
});
