import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/review/api";
import { renderAdmin } from "@/test/render";
import { AfterHire } from "./after-hire";

vi.mock("@/review/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/review/api")>()),
  getHiringState: vi.fn(),
  recordOutcome: vi.fn(),
}));

function state(overrides: Partial<api.HiringState>): api.HiringState {
  return {
    application_id: "a-1",
    candidate_id: "c-1",
    job_id: "j-1",
    job_title: "Backend Engineer",
    status: "selected",
    allowed: [],
    has_interview: true,
    decision: null,
    history: [],
    inputs: [],
    email: null,
    outcome: null,
    outcome_editable: true,
    ...overrides,
  };
}

beforeEach(() => {
  vi.mocked(api.recordOutcome).mockReset();
});

describe("how the job went", () => {
  it("records a choice, and takes it back", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getHiringState).mockResolvedValue(state({}));
    vi.mocked(api.recordOutcome)
      .mockResolvedValueOnce(state({ outcome: "as_expected" }))
      .mockResolvedValueOnce(state({}));
    renderAdmin(
      <dl>
        <AfterHire applicationId="a-1" />
      </dl>,
    );
    const choice = await screen.findByRole("combobox", { name: "How the job went" });
    await user.selectOptions(choice, "As expected");
    await waitFor(() => expect(choice).toHaveValue("as_expected"));
    expect(api.recordOutcome).toHaveBeenLastCalledWith("a-1", "as_expected");
    await user.selectOptions(choice, "Not recorded");
    await waitFor(() => expect(api.recordOutcome).toHaveBeenLastCalledWith("a-1", null));
  });

  it("is plain text for somebody who may only read", async () => {
    vi.mocked(api.getHiringState).mockResolvedValue(
      state({ outcome: "left_early", outcome_editable: false }),
    );
    renderAdmin(
      <dl>
        <AfterHire applicationId="a-1" />
      </dl>,
    );
    expect(await screen.findByText("Left in the first months")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("is nothing for somebody who wasn't selected", async () => {
    vi.mocked(api.getHiringState).mockResolvedValue(
      state({ status: "on_hold", outcome_editable: false }),
    );
    renderAdmin(
      <dl>
        <AfterHire applicationId="a-1" />
      </dl>,
    );
    await waitFor(() => expect(api.getHiringState).toHaveBeenCalled());
    expect(screen.queryByText("How the job went")).not.toBeInTheDocument();
  });
});
