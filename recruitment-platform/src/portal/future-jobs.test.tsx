import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { changeFutureJobs, type FutureJobs, replyToInvitation } from "./api";
import { FutureJobsPanel } from "./future-jobs";

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  changeFutureJobs: vi.fn(),
  replyToInvitation: vi.fn(),
}));

const NOT_KEPT: FutureJobs = {
  kept: false,
  given_at: null,
  keep_until: null,
  notice_version: "v-1",
  wording: "Acme may keep my resume for future jobs.",
  invitations: [],
};
const KEPT: FutureJobs = {
  ...NOT_KEPT,
  kept: true,
  given_at: "2026-12-01T10:00:00Z",
  keep_until: "2027-12-01T10:00:00Z",
};

beforeEach(() => {
  vi.mocked(changeFutureJobs).mockReset();
  vi.mocked(replyToInvitation).mockReset();
});

describe("being kept for future jobs", () => {
  it("agrees only on the press, to the words shown, and is taken back as easily", async () => {
    vi.mocked(changeFutureJobs)
      .mockResolvedValueOnce({ ok: true, state: KEPT })
      .mockResolvedValueOnce({ ok: true, state: NOT_KEPT });
    renderWithIntl(<FutureJobsPanel state={NOT_KEPT} />);
    expect(screen.getByText("Acme may keep my resume for future jobs.")).toBeVisible();
    expect(changeFutureJobs).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "I agree" }));
    expect(changeFutureJobs).toHaveBeenLastCalledWith("v-1");
    expect(await screen.findByText(/It ends by itself on 1 December 2027/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Take back my agreement" }));
    expect(changeFutureJobs).toHaveBeenLastCalledWith(null);
    expect(await screen.findByRole("button", { name: "I agree" })).toBeVisible();
  });

  it("answers a job they were asked about", async () => {
    const asked: FutureJobs = {
      ...KEPT,
      invitations: [
        {
          id: "p-1",
          job_title: "Backend Engineer",
          location: "Chennai",
          asked_at: "2026-12-10T10:00:00Z",
        },
      ],
    };
    vi.mocked(replyToInvitation).mockResolvedValue({ ok: true, state: KEPT });
    renderWithIntl(<FutureJobsPanel state={asked} />);
    await userEvent.click(screen.getByRole("button", { name: "Apply for Backend Engineer" }));
    expect(replyToInvitation).toHaveBeenCalledWith("p-1", true);
    expect(await screen.findByRole("status")).toHaveTextContent("You have applied");
    expect(screen.queryByText("Backend Engineer")).toBeNull();
  });

  it("says when it didn't work", async () => {
    vi.mocked(changeFutureJobs).mockResolvedValue({ ok: false, reason: "changed" });
    renderWithIntl(<FutureJobsPanel state={NOT_KEPT} />);
    await userEvent.click(screen.getByRole("button", { name: "I agree" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("out of date");
    expect(screen.getByRole("button", { name: "I agree" })).toBeEnabled();
  });
});
