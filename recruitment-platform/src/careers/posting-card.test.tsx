import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import { getPosting, type JobPosting, savePosting } from "./admin-api";
import { PostingCard } from "./posting-card";

vi.mock("./admin-api", async (original) => ({
  ...(await original<typeof import("./admin-api")>()),
  getPosting: vi.fn(),
  savePosting: vi.fn(),
}));

const POSTING: JobPosting = {
  job_id: "job-1",
  published: false,
  closes_on: null,
  show_salary: false,
  questions: [],
  shown: false,
  url: "https://candidate.hirevion.localhost/careers/acme/jobs/job-1",
};

beforeEach(() => {
  vi.mocked(getPosting).mockReset().mockResolvedValue(POSTING);
  vi.mocked(savePosting)
    .mockReset()
    .mockImplementation(async (_id, body) => ({ ...POSTING, ...body, shown: true }) as JobPosting);
});

describe("a job on the careers page", () => {
  it("is shown by a switch, with the recruiter's own questions", async () => {
    const user = userEvent.setup();
    renderAdmin(<PostingCard jobId="job-1" jobStatus="open" canEdit />);
    await user.click(await screen.findByRole("switch", { name: "Show on the careers page" }));
    await user.click(screen.getByRole("button", { name: "Add a question" }));
    await user.type(screen.getByLabelText("Question"), "Which shift?");
    await user.selectOptions(screen.getByLabelText("Kind of answer"), "choice");
    await user.type(screen.getByLabelText("Answers to choose from"), "Day{enter}Night");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(savePosting).toHaveBeenCalled());
    expect(vi.mocked(savePosting).mock.calls[0]?.[1]).toMatchObject({
      published: true,
      closes_on: null,
      questions: [
        { kind: "choice", label: "Which shift?", required: false, options: ["Day", "Night"] },
      ],
    });
    expect(await screen.findByText("Anyone can see this job now.")).toBeVisible();
    expect(screen.getByRole("link", { name: "See the job's page" })).toHaveAttribute(
      "href",
      POSTING.url,
    );
  });

  it("says why a job that is switched on can't be seen", async () => {
    vi.mocked(getPosting).mockResolvedValue({ ...POSTING, published: true, url: null });
    renderAdmin(<PostingCard jobId="job-1" jobStatus="open" canEdit={false} />);
    expect(await screen.findByText(/careers page is off/)).toBeVisible();
    expect(screen.getByRole("switch", { name: "Show on the careers page" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  });

  it("puts a refused question's reason beside it", async () => {
    vi.mocked(getPosting).mockResolvedValue({
      ...POSTING,
      published: true,
      questions: [{ id: "a", kind: "text", label: "Why us?", required: false, options: [] }],
    });
    vi.mocked(savePosting).mockRejectedValue(
      new ApiProblem({
        status: 422,
        code: "protected-topic",
        title: "This asks about a protected part of someone's life",
        errors: [{ pointer: "#/questions/0/label", detail: "Protected" }],
      } as unknown as ConstructorParameters<typeof ApiProblem>[0]),
    );
    const user = userEvent.setup();
    renderAdmin(<PostingCard jobId="job-1" jobStatus="open" canEdit />);
    const label = await screen.findByLabelText("Question");
    await user.clear(label);
    await user.type(label, "Are you married?");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(label).toBeInvalid());
    expect(label).toHaveAccessibleDescription(/Ask about the work instead/);
  });
});
