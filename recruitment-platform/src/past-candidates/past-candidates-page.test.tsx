import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as jobsApi from "@/jobs/api";
import { resetNavigation } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { PastCandidatesPage } from "./past-candidates-page";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./api", async (original) => ({
  ...(await original<typeof api>()),
  findPastCandidates: vi.fn(),
  contactPastCandidate: vi.fn(),
}));
vi.mock("@/jobs/api", async (original) => ({
  ...(await original<typeof jobsApi>()),
  getJob: vi.fn(),
}));

const ASHA: api.PastMatch = {
  candidate_id: "c-1",
  name: "Asha Rao",
  headline: "Backend Engineer",
  location: "Chennai",
  score: 78,
  match_category: "good",
  judged: 1,
  eligibility: "pass",
  gates: [],
  reasons: [
    {
      skill: "Python",
      required: true,
      status: "match",
      level: null,
      months: 60,
      quote: "Five years of Python at Acme",
    },
  ],
  missing: ["Kafka"],
  relevant_months: 60,
  last_contact: "2026-06-02T10:00:00Z",
  kept_until: "2027-06-01T10:00:00Z",
  earlier: [
    {
      application_id: "a-9",
      job_id: "j-9",
      job_reference: "JOB-9",
      job_title: "Data Engineer",
      applied_at: "2026-05-01T10:00:00Z",
      decision: "rejected",
    },
  ],
  contact: null,
  can_email: true,
  can_invite: true,
};
const LETTER = { subject: "A job for you: {{job}}", body: "Hello {{first_name}}," };
const FOUND: api.PastMatches = {
  items: [
    ASHA,
    { ...ASHA, candidate_id: "c-2", name: "Ravi Kumar", earlier: [], can_invite: false },
    { ...ASHA, candidate_id: "c-3", name: "Zoya Khan", earlier: [], contact: "declined" },
  ],
  total: 12,
  compared: 12,
  invite_letter: LETTER,
  add_letter: { subject: "We added you", body: "Hello {{first_name}}, we kept your resume." },
};

beforeEach(() => {
  resetNavigation("/jobs/j-1/past-candidates");
  vi.mocked(jobsApi.getJob)
    .mockReset()
    .mockResolvedValue({
      id: "j-1",
      title: "Backend Engineer",
      status: "open",
    } as jobsApi.Job);
  vi.mocked(api.findPastCandidates).mockReset().mockResolvedValue(FOUND);
  vi.mocked(api.contactPastCandidate).mockReset();
});

describe("past candidates for a job", () => {
  it("says why each fits, when they were last in touch, and what they applied for", async () => {
    renderAdmin(<PastCandidatesPage jobId="j-1" />);
    const asha = await screen.findByRole("listitem", { name: "Asha Rao" });
    expect(asha).toHaveTextContent("78 of 100");
    expect(asha).toHaveTextContent("Five years of Python at Acme");
    expect(asha).toHaveTextContent(/Not shown on the resume: Kafka/);
    expect(asha).toHaveTextContent(/Data Engineer, .*2026: Rejected/);
    expect(screen.getByText(/12 past candidates can be considered/)).toBeInTheDocument();
  });

  it("writes to nobody before the recruiter has read the email and sent it", async () => {
    vi.mocked(api.contactPastCandidate).mockResolvedValue({} as never);
    renderAdmin(<PastCandidatesPage jobId="j-1" />);
    await userEvent.click(await screen.findByRole("button", { name: "Invite Asha Rao to apply" }));
    const dialog = await screen.findByRole("dialog", { name: "Invite Asha Rao to apply" });
    expect(within(dialog).getByLabelText("Subject")).toHaveValue(LETTER.subject);
    expect(api.contactPastCandidate).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Send the invitation" }));
    await waitFor(() => expect(api.contactPastCandidate).toHaveBeenCalledTimes(1));
    const [job, kind, body, key] = vi.mocked(api.contactPastCandidate).mock.calls[0] ?? [];
    expect([job, kind, body]).toEqual(["j-1", "invite", { candidate_id: "c-1", ...LETTER }]);
    expect(key).toBeTruthy();
    // The list is read again, so that it says they were asked.
    await waitFor(() => expect(api.findPastCandidates).toHaveBeenCalledTimes(2));
  });

  it("adds someone with its own email, which tells them before they are in the job", async () => {
    vi.mocked(api.contactPastCandidate).mockResolvedValue({} as never);
    renderAdmin(<PastCandidatesPage jobId="j-1" />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Add Ravi Kumar to this job" }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Add Ravi Kumar to this job" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Send and add" }));
    await waitFor(() =>
      expect(vi.mocked(api.contactPastCandidate).mock.calls[0]?.slice(0, 2)).toEqual([
        "j-1",
        "add",
      ]),
    );
  });

  it("refuses an email with a detail nobody can fill in", async () => {
    renderAdmin(<PastCandidatesPage jobId="j-1" />);
    await userEvent.click(await screen.findByRole("button", { name: "Invite Asha Rao to apply" }));
    const dialog = await screen.findByRole("dialog");
    const text = within(dialog).getByLabelText("Text");
    await userEvent.clear(text);
    await userEvent.type(text, "Hello {{{{salary}}");
    expect(dialog).toHaveTextContent("We can't fill in {{salary}}");
    expect(within(dialog).getByRole("button", { name: "Send the invitation" })).toBeDisabled();
  });

  it("offers only what is possible, and nothing to someone who said no", async () => {
    renderAdmin(<PastCandidatesPage jobId="j-1" />);
    const ravi = await screen.findByRole("listitem", { name: "Ravi Kumar" });
    expect(within(ravi).getByRole("button", { name: /Invite/ })).toBeDisabled();
    expect(within(ravi).getByRole("button", { name: /Add/ })).toBeEnabled();
    expect(ravi).toHaveTextContent("They have no portal account");
    const zoya = screen.getByRole("listitem", { name: "Zoya Khan" });
    expect(zoya).toHaveTextContent("Not interested");
    expect(within(zoya).queryByRole("button")).toBeNull();
  });

  it("says why it couldn't be sent", async () => {
    vi.mocked(api.contactPastCandidate).mockRejectedValue(
      new ApiProblem({ type: "", title: "Taken back", status: 404, code: "candidate-not-found" }),
    );
    renderAdmin(<PastCandidatesPage jobId="j-1" />);
    await userEvent.click(await screen.findByRole("button", { name: "Invite Asha Rao to apply" }));
    await userEvent.click(await screen.findByRole("button", { name: "Send the invitation" }));
    await waitFor(() => expect(api.contactPastCandidate).toHaveBeenCalled());
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("explains an empty list without hinting at people who didn't agree", async () => {
    vi.mocked(api.findPastCandidates).mockResolvedValue({
      ...FOUND,
      items: [],
      total: 0,
      compared: 0,
    });
    renderAdmin(<PastCandidatesPage jobId="j-1" />);
    expect(await screen.findByText("No past candidates to look at")).toBeInTheDocument();
    expect(screen.getByText(/Only people who agreed/)).toBeInTheDocument();
  });

  it("writes to nobody for a job that isn't open", async () => {
    vi.mocked(jobsApi.getJob).mockResolvedValue({
      id: "j-1",
      title: "Backend Engineer",
      status: "draft",
    } as jobsApi.Job);
    renderAdmin(<PastCandidatesPage jobId="j-1" />);
    expect(await screen.findByText(/This job isn't open/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Invite Asha Rao to apply" })).toBeDisabled();
  });
});
