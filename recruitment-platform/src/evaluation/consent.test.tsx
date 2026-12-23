import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "@/data/api";
import { renderAdmin, renderWithIntl } from "@/test/render";
import { ConsentGiven, NotRecorded } from "./consent";

vi.mock("@/data/api", () => ({ apiClient: vi.fn() }));

const item = (purpose: string, accepted: boolean, withdrawn = false) => ({
  purpose,
  text: `What ${purpose} is for`,
  group: "record",
  required: false,
  accepted,
  withdrawn,
});

function answers(record: object | null) {
  const GET = record
    ? vi.fn().mockResolvedValue({ data: record })
    : vi.fn().mockRejectedValue(new Error("404"));
  vi.mocked(apiClient).mockReturnValue({ GET } as unknown as ReturnType<typeof apiClient>);
  return GET;
}

const RECORD = {
  interview_id: "iv-1",
  interview_reference: "IV-0042",
  job_title: "Backend Engineer",
  interview_status: "completed",
  asked_at: "2026-12-20T09:30:00Z",
  basis: "per_purpose",
  locale: "en-IN",
  notice_version: "2026-12-23",
  policies: {},
  changed_policies: [],
  items: [
    item("camera", true),
    item("audio", false),
    item("video", false, true),
    item("transcript", false, true),
  ],
  can_withdraw: true,
  withdrawn_at: "2026-12-22T09:30:00Z",
  effects: {
    deleted: { purposes: ["video"], recordings: 1, files: 9, pictures: 0 },
    asked: ["transcript"],
    not_deleted: null,
    request: "r-1",
  },
};

beforeEach(() => vi.mocked(apiClient).mockReset());

describe("ConsentGiven", () => {
  it("tells what was agreed, refused and taken back, and what the team still has to delete", async () => {
    answers(RECORD);
    const user = userEvent.setup();
    renderAdmin(<ConsentGiven interviewId="iv-1" />);
    expect(await screen.findByText(/version 2026-12-23/)).toBeVisible();
    expect(screen.getByText("Camera", { selector: "dd" })).toBeVisible();
    expect(screen.getByText(/Voice recording\. It wasn't collected/)).toBeVisible();
    expect(screen.getByText(/Camera recording and Transcript, on/)).toBeVisible();
    expect(screen.getByText("Deleted by itself: Camera recording.")).toBeVisible();
    expect(screen.getByText(/Still to delete by your team: Transcript/)).toBeVisible();
    await user.click(screen.getByText("The words they read"));
    expect(screen.getByText("What audio is for")).toBeVisible();
  });

  it("shows nothing for an interview whose candidate wasn't asked yet", async () => {
    const GET = answers(null);
    const { container } = renderAdmin(<ConsentGiven interviewId="iv-1" />);
    await vi.waitFor(() => expect(GET).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});

describe("NotRecorded", () => {
  it("explains a recording that doesn't exist", () => {
    renderWithIntl(<NotRecorded policy={{ declined: ["audio"], withdrawn: ["video"] }} />);
    expect(screen.getByText(/chose not to have this recorded: Voice recording\./)).toBeVisible();
    expect(screen.getByText(/took back their consent to this: Camera recording/)).toBeVisible();
  });

  it("says nothing when everything was agreed to", () => {
    const { container } = renderWithIntl(<NotRecorded policy={{}} />);
    expect(container).toBeEmptyDOMElement();
  });
});
