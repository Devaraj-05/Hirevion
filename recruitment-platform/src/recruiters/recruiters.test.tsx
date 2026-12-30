import { toast } from "@hirevion/ui";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as admin from "@/admin/api";
import * as jobs from "@/jobs/api";
import { resetNavigation, router } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { RecruiterPage } from "./recruiter-page";
import { InviteRecruiterButton, RecruitersOverview } from "./recruiters-page";

vi.setConfig({ testTimeout: 15_000 });

vi.mock("@hirevion/ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@hirevion/ui")>()),
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  listRecruiters: vi.fn(),
  getRecruiter: vi.fn(),
  reassignJobs: vi.fn(),
  activeRecruiters: vi.fn(),
}));
vi.mock("@/admin/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/admin/api")>()),
  listRoles: vi.fn(),
  inviteUser: vi.fn(),
  disableUser: vi.fn(),
  enableUser: vi.fn(),
  resendInvitation: vi.fn(),
}));
vi.mock("@/jobs/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/jobs/api")>()),
  listJobs: vi.fn(),
  getJobChoices: vi.fn(),
}));

function recruiter(overrides: Partial<api.Recruiter> = {}): api.Recruiter {
  return {
    id: "u-asha",
    name: "Asha Rao",
    email: "asha@acme.example.test",
    status: "active",
    last_active_at: "2026-12-05T09:30:00Z",
    jobs: 5,
    open_jobs: 2,
    resumes: 312,
    ranked: 180,
    interviews: 24,
    completed: 9,
    awaiting_decision: 2,
    selected: 3,
    rejected: 4,
    ...overrides,
  };
}

const ROWS = [
  recruiter(),
  recruiter({
    id: "u-bina",
    name: "Bina Iyer",
    email: "bina@acme.example.test",
    status: "invited",
    last_active_at: null,
    jobs: 0,
    open_jobs: 0,
    resumes: 0,
    ranked: 0,
    interviews: 0,
    completed: 0,
    awaiting_decision: 0,
    selected: 0,
    rejected: 0,
  }),
  recruiter({ id: "u-chitra", name: "Chitra Das", status: "disabled" }),
];
const ME = { id: "u-olivia", name: "Olivia Admin" };

beforeEach(() => {
  resetNavigation("/recruiters");
  vi.mocked(api.listRecruiters).mockReset();
  vi.mocked(api.listRecruiters).mockResolvedValue({
    items: ROWS,
    next_cursor: null,
    totals: {
      recruiters: 3,
      active: 1,
      invited: 1,
      disabled: 1,
      jobs: 10,
      open_jobs: 4,
      resumes: 624,
      ranked: 360,
      interviews: 48,
      completed: 18,
      awaiting_decision: 4,
      selected: 6,
      rejected: 8,
    },
  });
  vi.mocked(toast.success).mockReset();
  vi.mocked(toast.error).mockReset();
  vi.mocked(api.getRecruiter).mockReset();
  vi.mocked(api.getRecruiter).mockResolvedValue(recruiter());
  vi.mocked(admin.listRoles).mockResolvedValue([
    { id: "r-admin", key: "org_admin", name: "Organisation admin" },
    { id: "r-recruiter", key: "recruiter", name: "Recruiter" },
  ] as unknown as admin.Role[]);
  for (const call of [admin.inviteUser, admin.disableUser, admin.enableUser]) {
    vi.mocked(call).mockReset();
    vi.mocked(call).mockResolvedValue({} as admin.User);
  }
  vi.mocked(admin.resendInvitation).mockReset().mockResolvedValue(undefined);
  vi.mocked(api.activeRecruiters)
    .mockReset()
    .mockResolvedValue([recruiter(), recruiter({ id: "u-dev", name: "Dev Patel" })]);
  vi.mocked(api.reassignJobs).mockReset().mockResolvedValue({ jobs: 5 });
  vi.mocked(jobs.getJobChoices).mockResolvedValue({
    departments: [],
    interview_templates: [],
    teams: [],
    people: [],
  });
  vi.mocked(jobs.listJobs).mockReset();
  vi.mocked(jobs.listJobs).mockResolvedValue({ items: [], next_cursor: null });
});

describe("RecruitersOverview", () => {
  it("shows the organisation's figures and each recruiter with theirs", async () => {
    renderAdmin(<RecruitersOverview me={ME} />);
    const totals = await screen.findByLabelText("All recruiters");
    expect(totals).toHaveTextContent("Recruiters3");
    expect(totals).toHaveTextContent("Open jobs4");
    expect(totals).toHaveTextContent("Interviews held18");
    expect(totals).toHaveTextContent("Awaiting decision4");
    expect(totals).toHaveTextContent("Selected6");

    const table = screen.getByRole("table", { name: "Recruiters" });
    const [asha, bina, chitra] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(asha as HTMLElement).getByRole("link", { name: "Asha Rao" })).toHaveAttribute(
      "href",
      "/recruiters/u-asha",
    );
    expect(asha).toHaveTextContent("asha@acme.example.test");
    expect(asha).toHaveTextContent("Active");
    expect(asha).toHaveTextContent("2 open of 5");
    expect(asha).toHaveTextContent("9 held of 24");
    expect(asha).toHaveTextContent("5 Dec 2026");
    expect(bina).toHaveTextContent("Invited");
    expect(bina).toHaveTextContent("Never");
    expect(chitra).toHaveTextContent("Deactivated");
  });

  it("lists whoever needs the admin first, and marks the decisions that wait", async () => {
    renderAdmin(<RecruitersOverview me={ME} />);
    const table = await screen.findByRole("table", { name: "Recruiters" });
    expect(api.listRecruiters).toHaveBeenCalledWith(expect.objectContaining({ sort: "attention" }));
    expect(screen.getByText("Active first, most decisions waiting first")).toBeVisible();
    const [asha, bina] = within(table).getAllByTestId("awaiting-decision") as HTMLElement[];
    expect(asha).toHaveTextContent("2");
    expect(asha).toHaveAttribute("data-tone", "warning");
    // Nothing waits: a plain, quiet zero.
    expect(bina).toHaveTextContent("0");
    expect(bina).not.toHaveAttribute("data-tone");
  });

  it("sorts by a heading, in the address, and back again", async () => {
    const user = userEvent.setup();
    const { unmount } = renderAdmin(<RecruitersOverview me={ME} />);
    await screen.findByRole("table", { name: "Recruiters" });
    await user.click(screen.getByRole("button", { name: "Awaiting decision" }));
    expect(router.replace).toHaveBeenLastCalledWith("/recruiters?sort=-awaiting_decision", {
      scroll: false,
    });
    unmount();

    resetNavigation("/recruiters", "sort=-awaiting_decision&page=3");
    renderAdmin(<RecruitersOverview me={ME} />);
    await waitFor(() =>
      expect(api.listRecruiters).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "awaiting_decision" }),
      ),
    );
    const heading = await screen.findByRole("columnheader", { name: "Awaiting decision" });
    expect(heading).toHaveAttribute("aria-sort", "descending");
    expect(screen.queryByText("Active first, most decisions waiting first")).toBeNull();
    // Choosing it again returns to the page's own order; the new list starts at its first page.
    await user.click(within(heading).getByRole("button"));
    expect(router.replace).toHaveBeenLastCalledWith("/recruiters", { scroll: false });
  });

  it("gives all of somebody's jobs to one other person", async () => {
    const user = userEvent.setup();
    renderAdmin(<RecruitersOverview me={ME} />);
    const table = await screen.findByRole("table", { name: "Recruiters" });
    // Nothing to give away, so nothing offered.
    await user.click(within(table).getByRole("button", { name: "Actions for Bina Iyer" }));
    await screen.findByRole("menuitem", { name: "Resend invitation" });
    expect(screen.queryByRole("menuitem", { name: "Reassign jobs…" })).toBeNull();
    await user.keyboard("{Escape}");

    // Offered for somebody deactivated too: their work is still there.
    await user.click(within(table).getByRole("button", { name: "Actions for Chitra Das" }));
    expect(await screen.findByRole("menuitem", { name: "Reassign jobs…" })).toBeVisible();
    await user.keyboard("{Escape}");

    await user.click(within(table).getByRole("button", { name: "Actions for Asha Rao" }));
    await user.click(await screen.findByRole("menuitem", { name: "Reassign jobs…" }));
    const dialog = await screen.findByRole("dialog", { name: "Reassign Asha Rao's jobs" });
    const give = within(dialog).getByRole("button", { name: "Reassign 5 jobs" });
    expect(give).toBeDisabled();
    const to = within(dialog).getByRole("combobox", { name: "Give them to" });
    await within(to).findByRole("option", { name: "Dev Patel (2 open jobs)" });
    // Everyone who can take them, but not whoever has them now.
    expect(
      within(to)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Choose a person", "You (Olivia Admin)", "Dev Patel (2 open jobs)"]);
    await user.selectOptions(to, "u-dev");
    await user.click(give);
    await waitFor(() => expect(api.reassignJobs).toHaveBeenCalledWith("u-asha", "u-dev"));
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("Dev Patel now has Asha Rao's 5 jobs.", {}),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("offers to hand the jobs over while deactivating", async () => {
    const user = userEvent.setup();
    renderAdmin(<RecruitersOverview me={ME} />);
    const table = await screen.findByRole("table", { name: "Recruiters" });
    await user.click(within(table).getByRole("button", { name: "Actions for Asha Rao" }));
    await user.click(await screen.findByRole("menuitem", { name: "Deactivate" }));
    const dialog = await screen.findByRole("dialog", { name: "Deactivate Asha Rao?" });
    expect(dialog).toHaveTextContent("Asha Rao has 5 jobs, with 2 decisions waiting.");
    const to = within(dialog).getByRole("combobox", { name: "Give their jobs to" });
    expect(to).toHaveDisplayValue("Leave them with Asha Rao for now");
    await within(to).findByRole("option", { name: "Dev Patel (2 open jobs)" });
    await user.selectOptions(to, "u-dev");
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(api.reassignJobs).toHaveBeenCalledWith("u-asha", "u-dev"));
    // Signed out first: a cancelled password check must leave everything as it was.
    expect(vi.mocked(admin.disableUser).mock.invocationCallOrder[0]).toBeLessThan(
      vi.mocked(api.reassignJobs).mock.invocationCallOrder[0] as number,
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        "Asha Rao is deactivated. Dev Patel now has their 5 jobs.",
        {},
      ),
    );
  });

  it("says so when somebody is deactivated but their jobs stayed", async () => {
    const user = userEvent.setup();
    vi.mocked(api.reassignJobs).mockRejectedValue(new Error("offline"));
    renderAdmin(<RecruitersOverview me={ME} />);
    const table = await screen.findByRole("table", { name: "Recruiters" });
    await user.click(within(table).getByRole("button", { name: "Actions for Asha Rao" }));
    await user.click(await screen.findByRole("menuitem", { name: "Deactivate" }));
    const dialog = await screen.findByRole("dialog", { name: "Deactivate Asha Rao?" });
    const to = within(dialog).getByRole("combobox", { name: "Give their jobs to" });
    await within(to).findByRole("option", { name: "Dev Patel (2 open jobs)" });
    await user.selectOptions(to, "u-dev");
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        "Asha Rao is deactivated, but their jobs weren't reassigned. Choose Reassign jobs to try again.",
        {},
      ),
    );
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("doesn't offer jobs to somebody who may not manage them", async () => {
    const user = userEvent.setup();
    renderAdmin(<RecruitersOverview me={null} />);
    const table = await screen.findByRole("table", { name: "Recruiters" });
    await user.click(within(table).getByRole("button", { name: "Actions for Asha Rao" }));
    await user.click(await screen.findByRole("menuitem", { name: "Deactivate" }));
    const dialog = await screen.findByRole("dialog", { name: "Deactivate Asha Rao?" });
    expect(within(dialog).queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("menuitem", { name: "Reassign jobs…" })).toBeNull();
  });

  it("keeps the search and the status in the address", async () => {
    const user = userEvent.setup();
    renderAdmin(<RecruitersOverview me={ME} />);
    await screen.findByRole("table", { name: "Recruiters" });
    await user.selectOptions(screen.getByRole("combobox", { name: "Status" }), "invited");
    expect(router.replace).toHaveBeenCalledWith(expect.stringContaining("status=invited"), {
      scroll: false,
    });
    await user.type(screen.getByRole("searchbox", { name: "Search recruiters" }), "bina{Enter}");
    expect(router.replace).toHaveBeenCalledWith(expect.stringContaining("q=bina"), {
      scroll: false,
    });

    resetNavigation("/recruiters", "status=invited&q=bina");
    renderAdmin(<RecruitersOverview me={ME} />);
    await waitFor(() =>
      expect(api.listRecruiters).toHaveBeenCalledWith(
        expect.objectContaining({ status: "invited", q: "bina" }),
      ),
    );
  });

  it("deactivates a recruiter after asking, and offers what fits each status", async () => {
    const user = userEvent.setup();
    renderAdmin(<RecruitersOverview me={ME} />);
    const table = await screen.findByRole("table", { name: "Recruiters" });

    await user.click(within(table).getByRole("button", { name: "Actions for Bina Iyer" }));
    expect(await screen.findByRole("menuitem", { name: "Resend invitation" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Deactivate" })).toBeNull();
    await user.click(screen.getByRole("menuitem", { name: "Resend invitation" }));
    await waitFor(() => expect(admin.resendInvitation).toHaveBeenCalledWith("u-bina"));

    await user.click(within(table).getByRole("button", { name: "Actions for Chitra Das" }));
    await user.click(await screen.findByRole("menuitem", { name: "Reactivate" }));
    await waitFor(() => expect(admin.enableUser).toHaveBeenCalledWith("u-chitra"));

    await user.click(within(table).getByRole("button", { name: "Actions for Asha Rao" }));
    await user.click(await screen.findByRole("menuitem", { name: "Deactivate" }));
    const dialog = await screen.findByRole("dialog", { name: "Deactivate Asha Rao?" });
    expect(admin.disableUser).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(admin.disableUser).toHaveBeenCalledWith("u-asha"));
  });

  it("invites a recruiter by name and email, as a Recruiter", async () => {
    const user = userEvent.setup();
    renderAdmin(<InviteRecruiterButton />);
    await user.click(screen.getByRole("button", { name: "Invite recruiter" }));
    expect(router.replace).toHaveBeenCalledWith("/recruiters?invite=1", { scroll: false });

    resetNavigation("/recruiters", "invite=1");
    renderAdmin(<RecruitersOverview me={ME} />);
    const sheet = await screen.findByRole("dialog", { name: "Invite a recruiter" });
    await user.type(within(sheet).getByLabelText("Name"), "Dev Patel");
    await user.type(within(sheet).getByLabelText("Work email"), "dev@acme.example.test");
    await user.click(within(sheet).getByRole("button", { name: "Send invitation" }));
    await waitFor(() =>
      expect(admin.inviteUser).toHaveBeenCalledWith(
        {
          name: "Dev Patel",
          email: "dev@acme.example.test",
          locale: "en-IN",
          role_ids: ["r-recruiter"],
        },
        expect.any(String),
      ),
    );
    expect(router.replace).toHaveBeenCalledWith("/recruiters", { scroll: false });
  });
});

describe("RecruiterPage", () => {
  it("shows one recruiter, where their work stands, and their jobs", async () => {
    resetNavigation("/recruiters/u-asha");
    renderAdmin(<RecruiterPage id="u-asha" me={ME} />);
    expect(await screen.findByRole("heading", { level: 1, name: "Asha Rao" })).toBeVisible();
    expect(screen.getByRole("link", { name: "All recruiters" })).toHaveAttribute(
      "href",
      "/recruiters",
    );
    expect(screen.getByText("asha@acme.example.test")).toBeVisible();
    expect(screen.getByText("Active")).toBeVisible();
    expect(screen.getByRole("button", { name: "Deactivate" })).toBeVisible();
    expect(screen.getByRole("group", { name: "Where their jobs stand" })).toBeVisible();
    const stages = screen.getAllByTestId("pipeline-stage");
    expect(stages.map((stage) => within(stage).getByRole("definition").textContent)).toEqual([
      "312",
      "180",
      "24",
      "9",
      "3",
    ]);
    expect(screen.getByText("2 open of 5 jobs")).toBeVisible();
    expect(screen.getByText("2 awaiting a decision")).toHaveAttribute("data-tone", "warning");
    expect(screen.getByRole("button", { name: "Reassign jobs…" })).toBeVisible();
    await waitFor(() =>
      expect(jobs.listJobs).toHaveBeenCalledWith(
        expect.objectContaining({ recruiter_id: "u-asha" }),
      ),
    );
    expect(screen.queryByRole("combobox", { name: "Recruiter" })).toBeNull();
  });

  it("says when there is no such recruiter", async () => {
    const { ApiProblem } = await import("@hirevion/api-client");
    vi.mocked(api.getRecruiter).mockRejectedValue(
      new ApiProblem({
        type: "urn:hirevion:problem:recruiter-not-found",
        title: "No such recruiter",
        status: 404,
        code: "recruiter-not-found",
      }),
    );
    renderAdmin(<RecruiterPage id="u-nobody" me={ME} />);
    expect(await screen.findByText("This recruiter doesn't exist")).toBeVisible();
  });
});
