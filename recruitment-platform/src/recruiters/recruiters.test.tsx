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

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  listRecruiters: vi.fn(),
  getRecruiter: vi.fn(),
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
    selected: 0,
    rejected: 0,
  }),
  recruiter({ id: "u-chitra", name: "Chitra Das", status: "disabled" }),
];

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
      selected: 6,
      rejected: 8,
    },
  });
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
    renderAdmin(<RecruitersOverview />);
    const totals = await screen.findByLabelText("All recruiters");
    expect(totals).toHaveTextContent("Recruiters3");
    expect(totals).toHaveTextContent("Open jobs4");
    expect(totals).toHaveTextContent("Interviews held18");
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

  it("keeps the search and the status in the address", async () => {
    const user = userEvent.setup();
    renderAdmin(<RecruitersOverview />);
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
    renderAdmin(<RecruitersOverview />);
    await waitFor(() =>
      expect(api.listRecruiters).toHaveBeenCalledWith(
        expect.objectContaining({ status: "invited", q: "bina" }),
      ),
    );
  });

  it("deactivates a recruiter after asking, and offers what fits each status", async () => {
    const user = userEvent.setup();
    renderAdmin(<RecruitersOverview />);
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
    renderAdmin(<RecruitersOverview />);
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
    renderAdmin(<RecruiterPage id="u-asha" />);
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
    renderAdmin(<RecruiterPage id="u-nobody" />);
    expect(await screen.findByText("This recruiter doesn't exist")).toBeVisible();
  });
});
