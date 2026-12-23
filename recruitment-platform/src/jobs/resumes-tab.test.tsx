import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as candidatesApi from "@/candidates/api";
import { resetNavigation } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as jobsApi from "./api";
import { ResumesTab } from "./resumes-tab";
import { job } from "./test-data";

vi.setConfig({ testTimeout: 15_000 });

vi.mock("@/candidates/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/candidates/api")>()),
  uploadResume: vi.fn(),
  listResumes: vi.fn(),
  getResumeSummary: vi.fn(),
}));
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  retryDocument: vi.fn(),
}));

function resume(overrides: Partial<candidatesApi.ResumeDocument>): candidatesApi.ResumeDocument {
  return {
    id: "doc-1",
    kind: "resume",
    status: "parsed",
    filename: "asha.pdf",
    content_type: "application/pdf",
    size: 1200,
    error_code: null,
    attempts: 1,
    parent_id: null,
    flags: {},
    can_open: true,
    candidate: { id: "c-1", name: "Asha Rao" },
    created_at: "2026-10-03T00:00:00Z",
    updated_at: "2026-10-03T00:00:00Z",
    ...overrides,
  };
}

beforeEach(() => {
  resetNavigation("/jobs/j-1");
  vi.mocked(candidatesApi.uploadResume).mockReset();
  vi.mocked(candidatesApi.listResumes).mockReset();
  vi.mocked(candidatesApi.getResumeSummary).mockResolvedValue({
    files: 0,
    resumes: 0,
    ready: 0,
    reading: 0,
    failed: 0,
  });
});

describe("ResumesTab", () => {
  it("sends each file in its own request with its own key", async () => {
    const user = userEvent.setup();
    vi.mocked(candidatesApi.listResumes).mockResolvedValue({ items: [], next_cursor: null });
    vi.mocked(candidatesApi.uploadResume).mockResolvedValue(resume({ status: "uploaded" }));
    renderAdmin(<ResumesTab job={job()} canUpload />);

    await user.upload(screen.getByLabelText("Choose files"), [
      new File(["Asha"], "asha.pdf", { type: "application/pdf" }),
      new File(["Ravi"], "ravi.txt", { type: "text/plain" }),
    ]);
    await waitFor(() => expect(candidatesApi.uploadResume).toHaveBeenCalledTimes(2));
    const calls = vi.mocked(candidatesApi.uploadResume).mock.calls;
    expect(calls.map(([job, file]) => [job, file.name])).toEqual([
      ["j-1", "asha.pdf"],
      ["j-1", "ravi.txt"],
    ]);
    expect(new Set(calls.map(([, , key]) => key)).size).toBe(2);
    expect(await screen.findAllByText("Sent")).toHaveLength(2);
  });

  it("waits when the server is busy, and sends the file again with the same key", async () => {
    const user = userEvent.setup();
    vi.mocked(candidatesApi.listResumes).mockResolvedValue({ items: [], next_cursor: null });
    vi.mocked(candidatesApi.uploadResume)
      .mockRejectedValueOnce(
        new ApiProblem({
          type: "about:blank",
          title: "Too many requests",
          status: 429,
          code: "rate-limited",
        }),
      )
      .mockResolvedValue(resume({ status: "uploaded" }));
    renderAdmin(<ResumesTab job={job()} canUpload busyWaitsMs={[10]} />);

    await user.upload(
      screen.getByLabelText("Choose files"),
      new File(["Asha"], "asha.pdf", { type: "application/pdf" }),
    );
    expect(await screen.findByText("Sent")).toBeInTheDocument();
    const keys = vi.mocked(candidatesApi.uploadResume).mock.calls.map(([, , key]) => key);
    expect(keys).toHaveLength(2);
    expect(new Set(keys).size).toBe(1);
  });

  it("counts a large batch, lists only what needs attention, and reads the lists once", async () => {
    const user = userEvent.setup();
    vi.mocked(candidatesApi.listResumes).mockResolvedValue({ items: [], next_cursor: null });
    vi.mocked(candidatesApi.uploadResume).mockImplementation(async (_job, file) => {
      if (file.name === "resume-7.pdf") {
        throw new ApiProblem({ type: "about:blank", title: "Empty", status: 422, code: "empty" });
      }
      return resume({ status: "uploaded" });
    });
    renderAdmin(<ResumesTab job={job()} canUpload />);
    await waitFor(() => expect(candidatesApi.listResumes).toHaveBeenCalledTimes(1));

    await user.upload(
      screen.getByLabelText("Choose files"),
      Array.from(
        { length: 60 },
        (_, number) => new File(["x"], `resume-${number}.pdf`, { type: "application/pdf" }),
      ),
    );
    expect(await screen.findByText("59 of 60 files sent, 1 not sent")).toBeInTheDocument();
    const list = within(screen.getByRole("region", { name: "Uploads" }));
    expect(list.getAllByRole("listitem")).toHaveLength(1);
    expect(list.getByText("Not sent: the file is empty")).toBeInTheDocument();
    await waitFor(() => expect(candidatesApi.listResumes).toHaveBeenCalledTimes(2));
  });

  it("polls while anything is unfinished, and stops once all is final", async () => {
    vi.mocked(candidatesApi.listResumes)
      .mockResolvedValueOnce({
        items: [resume({ status: "parsing", candidate: null })],
        next_cursor: null,
      })
      .mockResolvedValue({ items: [resume({})], next_cursor: null });
    renderAdmin(<ResumesTab job={job()} canUpload pollMs={20} />);

    expect(await screen.findByText("Reading the resume")).toBeInTheDocument();
    expect(await screen.findByText("Asha Rao")).toBeInTheDocument();
    const calls = vi.mocked(candidatesApi.listResumes).mock.calls.length;
    await new Promise((resolve) => setTimeout(resolve, 120));
    expect(vi.mocked(candidatesApi.listResumes).mock.calls.length).toBe(calls);
  });

  it("does not poll while its tab is hidden", async () => {
    vi.mocked(candidatesApi.listResumes).mockResolvedValue({
      items: [resume({ status: "parsing", candidate: null })],
      next_cursor: null,
    });
    renderAdmin(<ResumesTab job={job()} canUpload pollMs={20} active={false} />);

    expect(await screen.findByText("Reading the resume")).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 120));
    expect(vi.mocked(candidatesApi.listResumes)).toHaveBeenCalledTimes(1);
  });

  it("offers Retry for a failed resume and shows flags", async () => {
    const user = userEvent.setup();
    vi.mocked(candidatesApi.listResumes).mockResolvedValue({
      items: [
        resume({ id: "doc-2", status: "failed", error_code: "unreadable", candidate: null }),
        resume({ flags: { injection: ["ignore previous instructions"] } }),
      ],
      next_cursor: null,
    });
    vi.mocked(jobsApi.retryDocument).mockResolvedValue({
      id: "doc-2",
      status: "uploaded",
      filename: "asha.pdf",
      content_type: "application/pdf",
      size: 1200,
      error_code: null,
      attempts: 1,
      created_at: "2026-10-03T00:00:00Z",
      updated_at: "2026-10-03T00:00:00Z",
    });
    renderAdmin(<ResumesTab job={job()} canUpload />);

    expect(
      await screen.findByText("Contains instructions aimed at AI screening"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try asha.pdf again" }));
    await waitFor(() => expect(jobsApi.retryDocument).toHaveBeenCalledWith("doc-2"));
  });

  it("opens a resume in a new tab, unless the file can't be opened", async () => {
    vi.mocked(candidatesApi.listResumes).mockResolvedValue({
      items: [
        resume({}),
        resume({
          id: "doc-2",
          filename: "bad.pdf",
          status: "quarantined",
          can_open: false,
          candidate: null,
        }),
      ],
      next_cursor: null,
    });
    renderAdmin(<ResumesTab job={job()} canUpload />);
    const link = await screen.findByRole("link", { name: "asha.pdf (opens in a new tab)" });
    expect(link).toHaveAttribute("href", "/api/v1/documents/doc-1/download?view=true");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener");
    expect(screen.getByText("bad.pdf")).toBeVisible();
    expect(screen.queryByRole("link", { name: /bad\.pdf/ })).toBeNull();
    // The candidate leads: people are what a recruiter looks for.
    expect(
      screen
        .getAllByRole("columnheader")
        .map((header) => header.textContent)
        .slice(0, 2),
    ).toEqual(["Candidate", "File"]);
  });

  it("pages through the resumes, saying which are shown", async () => {
    const user = userEvent.setup();
    vi.mocked(candidatesApi.getResumeSummary).mockResolvedValue({
      files: 26,
      resumes: 26,
      ready: 26,
      reading: 0,
      failed: 0,
    });
    vi.mocked(candidatesApi.listResumes)
      .mockResolvedValueOnce({
        items: Array.from({ length: 25 }, (_, at) =>
          resume({ id: `doc-${at}`, filename: at === 0 ? "first.pdf" : `r${at}.pdf` }),
        ),
        next_cursor: "page-2",
      })
      .mockResolvedValue({
        items: [resume({ id: "doc-25", filename: "last.pdf", candidate: null })],
        next_cursor: null,
      });
    renderAdmin(<ResumesTab job={job()} canUpload />);
    expect(await screen.findByText("first.pdf")).toBeInTheDocument();
    expect(await screen.findByText("1–25 of 26")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("last.pdf")).toBeInTheDocument();
    expect(screen.queryByText("first.pdf")).not.toBeInTheDocument();
    expect(screen.getByText("26–26 of 26")).toBeInTheDocument();
    expect(candidatesApi.listResumes).toHaveBeenLastCalledWith(
      "j-1",
      expect.objectContaining({ cursor: "page-2", limit: 25 }),
    );
  });

  it("sums up the job's resumes", async () => {
    vi.mocked(candidatesApi.getResumeSummary).mockResolvedValue({
      files: 13,
      resumes: 12,
      ready: 9,
      reading: 0,
      failed: 3,
    });
    vi.mocked(candidatesApi.listResumes).mockResolvedValue({
      items: [resume({})],
      next_cursor: null,
    });
    renderAdmin(<ResumesTab job={job({ ranked: 7 })} canUpload />);
    const figures = await screen.findByLabelText("Resumes at a glance");
    expect(
      within(figures)
        .getAllByRole("term")
        .map((term) => term.textContent),
    ).toEqual(["Total", "Ready", "Reading", "Failed", "Ranked"]);
    expect(
      within(figures)
        .getAllByRole("definition")
        .map((value) => value.textContent),
    ).toEqual(["12", "9", "0", "3", "7"]);
  });

  it("says resumes uploaded here stay with this job", async () => {
    vi.mocked(candidatesApi.listResumes).mockResolvedValue({ items: [], next_cursor: null });
    renderAdmin(<ResumesTab job={job()} canUpload />);
    expect(
      await screen.findByText("Resumes you upload here are used only for this job."),
    ).toBeInTheDocument();
  });

  it("says why a file was refused, in words, and when the network failed", async () => {
    const user = userEvent.setup();
    vi.mocked(candidatesApi.listResumes).mockResolvedValue({ items: [], next_cursor: null });
    vi.mocked(candidatesApi.uploadResume)
      .mockRejectedValueOnce(
        new ApiProblem({
          type: "about:blank",
          status: 422,
          code: "unsupported-type",
          title: "Unsupported",
          detail: "Upload a PDF, Word (.docx), text, JPG, PNG or TIFF file, or a ZIP of them",
        }),
      )
      .mockRejectedValueOnce(new TypeError("Failed to fetch"));
    renderAdmin(<ResumesTab job={job()} canUpload />);
    await user.upload(screen.getByLabelText("Choose files"), [
      new File(["x"], "song.txt"),
      new File(["y"], "asha.pdf"),
    ]);
    expect(await screen.findByText(/isn't a kind of file we read/)).toBeInTheDocument();
    expect(await screen.findByText(/couldn't reach the server/)).toBeInTheDocument();
    expect(screen.queryByText(/TypeError|Failed to fetch/)).not.toBeInTheDocument();
  });

  it("says when the resumes could not be loaded", async () => {
    vi.mocked(candidatesApi.listResumes).mockRejectedValue(new Error("offline"));
    renderAdmin(<ResumesTab job={job()} canUpload />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/couldn't be loaded/);
  });

  it("lets someone without the permission look but not upload", async () => {
    vi.mocked(candidatesApi.listResumes).mockResolvedValue({ items: [], next_cursor: null });
    renderAdmin(<ResumesTab job={job()} canUpload={false} />);
    expect(await screen.findByText(/uploading them needs/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Choose files")).not.toBeInTheDocument();
  });
});
