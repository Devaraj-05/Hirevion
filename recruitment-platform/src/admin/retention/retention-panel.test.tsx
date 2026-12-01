import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import { getRetention, listHolds, placeHold, releaseHold, saveRetention } from "./api";
import { RetentionPanel } from "./retention-panel";

vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  getRetention: vi.fn(),
  saveRetention: vi.fn(),
  listHolds: vi.fn(),
  placeHold: vi.fn(),
  releaseHold: vi.fn(),
}));

const POLICY = {
  screen_recordings: 90,
  camera_recordings: 90,
  third_eye_recordings: 90,
  proctor_events: 90,
  interview_reports: 365,
  audit_logs: 365,
};
const HOLD = {
  id: "h-1",
  subject_type: "candidate",
  subject_id: "c-1",
  reason: "Claim 2026-41",
  placed_by: "u-1",
  created_at: "2026-11-30T10:00:00Z",
  released_by: null,
  released_at: null,
  release_reason: null,
};

beforeEach(() => {
  vi.mocked(getRetention).mockResolvedValue(POLICY);
  vi.mocked(saveRetention).mockImplementation(async (policy) => policy);
  vi.mocked(listHolds).mockResolvedValue([HOLD]);
  vi.mocked(placeHold).mockResolvedValue(HOLD);
  vi.mocked(releaseHold).mockResolvedValue({ ...HOLD, released_at: "2026-12-01T10:00:00Z" });
});

describe("RetentionPanel", () => {
  it("shows each class's days and saves a change", async () => {
    const user = userEvent.setup();
    renderAdmin(<RetentionPanel />);
    const screen_ = await screen.findByLabelText("Screen recordings");
    expect(screen_).toHaveValue(90);
    expect(screen.getByLabelText("Audit log")).toHaveAttribute("min", "365");
    await user.clear(screen_);
    await user.type(screen_, "30");
    await user.click(screen.getByRole("button", { name: "Save retention" }));
    expect(saveRetention).toHaveBeenCalledWith({ ...POLICY, screen_recordings: 30 });
  });

  it("lists holds, places one and releases one with a reason", async () => {
    const user = userEvent.setup();
    renderAdmin(<RetentionPanel />);
    expect(await screen.findByText("Claim 2026-41")).toBeVisible();
    await user.type(screen.getByLabelText("Its ID"), "iv-9");
    await user.selectOptions(screen.getByLabelText("Hold a"), "interview");
    await user.type(screen.getByLabelText("Reason"), "Regulator inquiry");
    await user.click(screen.getByRole("button", { name: "Place hold" }));
    expect(placeHold).toHaveBeenCalledWith("interview", "iv-9", "Regulator inquiry");
    await user.click(screen.getByRole("button", { name: "Release" }));
    const dialog = screen.getByRole("dialog", { name: "Release this hold?" });
    await user.type(within(dialog).getByLabelText("Reason"), "Settled");
    await user.click(within(dialog).getByRole("button", { name: "Release hold" }));
    expect(releaseHold).toHaveBeenCalledWith("h-1", "Settled");
  });
});
