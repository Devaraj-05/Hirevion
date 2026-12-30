import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { eraseCandidate } from "@/admin/retention/api";
import { renderAdmin } from "@/test/render";
import {
  type CandidateRequest,
  listCandidateRequests,
  updateCandidateRequest,
} from "./requests-api";
import { CandidateRequests } from "./requests-page";

vi.mock("@/admin/retention/api", async (original) => ({
  ...(await original<typeof import("@/admin/retention/api")>()),
  eraseCandidate: vi.fn(),
}));

vi.mock("./requests-api", async (original) => ({
  ...(await original<typeof import("./requests-api")>()),
  listCandidateRequests: vi.fn(),
  updateCandidateRequest: vi.fn(),
}));

const REQUEST: CandidateRequest = {
  id: "rq-1",
  reference: "RQ-1A2B3C4D",
  kind: "reschedule",
  status: "open",
  message: "I'm travelling that week",
  details: { preferred: "After the 20th" },
  response: null,
  candidate_id: "c-1",
  candidate_name: "Asha Rao",
  candidate_email: "asha@example.test",
  interview_id: "iv-1",
  interview_reference: "IV-0042",
  handled_by: null,
  handled_at: null,
  created_at: "2026-10-12T05:00:00Z",
  updated_at: "2026-10-12T05:00:00Z",
};

beforeEach(() => {
  vi.mocked(listCandidateRequests).mockReset();
  vi.mocked(updateCandidateRequest).mockReset();
  vi.mocked(listCandidateRequests).mockResolvedValue({ items: [REQUEST], next_cursor: null });
});

describe("CandidateRequests", () => {
  it("lists requests with the candidate, the kind and the interview", async () => {
    renderAdmin(<CandidateRequests canManage />);
    const row = (await screen.findByText("RQ-1A2B3C4D")).closest("tr") as HTMLElement;
    expect(within(row).getByText("Asha Rao")).toBeVisible();
    expect(within(row).getByText("Reschedule an interview")).toBeVisible();
    expect(within(row).getByText("About interview IV-0042")).toBeVisible();
    expect(within(row).getByText("Received")).toBeVisible();
  });

  it("starts with what nobody has answered yet, and filters by status", async () => {
    const user = userEvent.setup();
    renderAdmin(<CandidateRequests canManage />);
    await screen.findByText("RQ-1A2B3C4D");
    expect(listCandidateRequests).toHaveBeenLastCalledWith("open", null);
    await user.selectOptions(screen.getByLabelText("Status"), "");
    expect(listCandidateRequests).toHaveBeenLastCalledWith(null, null);
  });

  it("records a reply and a new status", async () => {
    vi.mocked(updateCandidateRequest).mockResolvedValue({ ...REQUEST, status: "resolved" });
    const user = userEvent.setup();
    renderAdmin(<CandidateRequests canManage />);
    await user.click(await screen.findByRole("button", { name: "Update RQ-1A2B3C4D" }));
    const dialog = screen.getByRole("dialog", { name: "Update the request" });
    expect(within(dialog).getByText("I'm travelling that week")).toBeVisible();
    expect(within(dialog).getByText("After the 20th")).toBeVisible();
    await user.selectOptions(within(dialog).getByLabelText("New status"), "resolved");
    await user.type(within(dialog).getByLabelText("Reply to the candidate"), "Moved to the 22nd");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(updateCandidateRequest).toHaveBeenCalledWith("rq-1", {
      status: "resolved",
      response: "Moved to the 22nd",
    });
  });

  it("doesn't decline a request without a word", async () => {
    vi.mocked(updateCandidateRequest).mockResolvedValue({ ...REQUEST, status: "declined" });
    const user = userEvent.setup();
    renderAdmin(<CandidateRequests canManage />);
    await user.click(await screen.findByRole("button", { name: "Update RQ-1A2B3C4D" }));
    const dialog = screen.getByRole("dialog", { name: "Update the request" });
    await user.selectOptions(within(dialog).getByLabelText("New status"), "declined");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(updateCandidateRequest).not.toHaveBeenCalled();
    const reply = within(dialog).getByLabelText("Reply to the candidate");
    expect(reply).toHaveAccessibleDescription("Say why, so the candidate understands.");
    await user.type(reply, "The panel is full that week");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(updateCandidateRequest).toHaveBeenCalledWith("rq-1", {
      status: "declined",
      response: "The panel is full that week",
    });
  });

  it("offers no update without the permission", async () => {
    renderAdmin(<CandidateRequests canManage={false} />);
    await screen.findByText("RQ-1A2B3C4D");
    expect(screen.queryByRole("button", { name: /Update/ })).toBeNull();
  });

  it("offers a data-access request's complete data as a download", async () => {
    vi.mocked(listCandidateRequests).mockResolvedValue({
      items: [{ ...REQUEST, kind: "data_access" }],
      next_cursor: null,
    });
    renderAdmin(<CandidateRequests canManage />);
    const link = await screen.findByRole("link", {
      name: "Download the data for request RQ-1A2B3C4D",
    });
    expect(link).toHaveAttribute("href", "/api/v1/candidates/c-1/data-export");
  });

  it("erases on a data-erasure request only with the retention permission and a confirmation", async () => {
    vi.mocked(eraseCandidate).mockResolvedValue({
      candidate_id: "c-1",
      applications: 1,
      interviews: 1,
      files: 3,
    });
    vi.mocked(listCandidateRequests).mockResolvedValue({
      items: [{ ...REQUEST, kind: "data_erasure" }],
      next_cursor: null,
    });
    const user = userEvent.setup();
    const { unmount } = renderAdmin(<CandidateRequests canManage />);
    await screen.findByText("RQ-1A2B3C4D");
    expect(screen.queryByRole("button", { name: /Erase the data/ })).toBeNull();
    // "Resolved" alone deletes nothing, so they are told who does.
    await user.click(screen.getByRole("button", { name: "Update RQ-1A2B3C4D" }));
    expect(screen.getByText(/^Only an admin can delete it, on this page\./)).toBeVisible();
    unmount();
    renderAdmin(<CandidateRequests canManage canErase />);
    await user.click(
      await screen.findByRole("button", { name: "Erase the data for request RQ-1A2B3C4D" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Erase Asha Rao's data?" });
    const erase = within(dialog).getByRole("button", { name: "Erase data" });
    expect(erase).toBeDisabled();
    await user.click(within(dialog).getByLabelText("I understand this can't be undone"));
    await user.click(erase);
    expect(eraseCandidate).toHaveBeenCalledWith("c-1");
  });

  it("lets a retention admin without request rights carry out an erasure", async () => {
    vi.mocked(listCandidateRequests).mockResolvedValue({
      items: [{ ...REQUEST, kind: "data_erasure" }],
      next_cursor: null,
    });
    renderAdmin(<CandidateRequests canManage={false} canErase />);
    expect(
      await screen.findByRole("button", { name: "Erase the data for request RQ-1A2B3C4D" }),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: /Update/ })).toBeNull();
  });
});
