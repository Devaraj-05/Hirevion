import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DEV_SESSIONS } from "@/auth/dev-sessions";
import type { Session } from "@/auth/permissions";
import { resetNavigation } from "@/test/navigation";
import { renderWithIntl } from "@/test/render";
import { AppShell } from "./app-shell";

vi.mock("@/auth/dev-actions", () => ({ signInAsDevRole: vi.fn(), signOut: vi.fn() }));

function renderShell(session: Session = DEV_SESSIONS.recruiter, path = "/jobs") {
  resetNavigation(path);
  renderWithIntl(
    <AppShell session={session} devTools={false}>
      <p>Page content</p>
    </AppShell>,
  );
  return userEvent.setup();
}

describe("AppShell", () => {
  it("puts the skip link first, pointing at the main content", async () => {
    const user = renderShell();
    await user.tab();
    const skip = screen.getByRole("link", { name: "Skip to content" });
    expect(skip).toHaveFocus();
    expect(skip).toHaveAttribute("href", "#main");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
    expect(within(screen.getByRole("main")).getByText("Page content")).toBeInTheDocument();
  });

  it("keeps the account at the foot of the sidebar, with the person's name", async () => {
    const user = renderShell();
    const account = screen.getByRole("button", { name: /Your account/ });
    expect(account).toHaveTextContent("Ravi Recruiter");
    await user.click(account);
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toBeInTheDocument();
  });

  it("has no command palette or sidebar toggle, and no bell where nobody can be told", () => {
    renderShell();
    expect(screen.queryByRole("button", { name: /Search pages/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Notifications" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Collapse sidebar" })).toBeNull();
  });
});
