import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "@/data/api";
import { renderAdmin } from "@/test/render";
import { IdentityCheck } from "./identity";

vi.mock("@/data/api", () => ({ apiClient: vi.fn() }));

const photo = (id: string, kind: string, more = {}) => ({
  id,
  kind,
  document_type: null,
  covered: null,
  width: 1280,
  height: 720,
  quality: {},
  taken_at: "2026-12-23T09:30:00Z",
  ...more,
});
const READY = {
  interview_id: "iv-1",
  state: "ready",
  asked: "photo_and_id",
  refused: [],
  other_way_at: null,
  photos: [
    photo("p-1", "face"),
    photo("p-2", "document", { document_type: "voter_id", covered: true }),
    photo("p-3", "start"),
    photo("p-4", "end"),
  ],
  decision: null,
  delete_by: "2027-01-22T09:30:00Z",
  photos_deleted_at: null,
};
const DECIDED = {
  ...READY,
  state: "compared",
  decision: {
    outcome: "different_person",
    method: "photos",
    note: "The person in the interview is older",
    decided_by_name: "Meera Iyer",
    decided_at: "2026-12-23T11:00:00Z",
  },
};

function api(check: object | null) {
  const GET = vi.fn(async (path: string) =>
    path.endsWith("{photo_id}") ? { data: new Blob(["jpeg"]) } : { data: check },
  );
  const POST = vi.fn().mockResolvedValue({ data: DECIDED });
  vi.mocked(apiClient).mockReturnValue({ GET, POST } as unknown as ReturnType<typeof apiClient>);
  return { GET, POST };
}

beforeEach(() => {
  vi.mocked(apiClient).mockReset();
  let made = 0;
  URL.createObjectURL = vi.fn(() => `blob:photo-${++made}`);
  URL.revokeObjectURL = vi.fn();
});

describe("IdentityCheck", () => {
  it("opens the photos only when asked, because every look is logged", async () => {
    const { GET } = api(READY);
    const user = userEvent.setup();
    renderAdmin(<IdentityCheck interviewId="iv-1" canDecide />);
    expect(await screen.findByText(/No software compares faces/)).toBeVisible();
    expect(GET).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Open the 4 photos" }));
    expect(await screen.findByRole("img", { name: "Photo before the interview" })).toBeVisible();
    expect(await screen.findByRole("img", { name: "ID: voter ID" })).toBeVisible();
    expect(screen.getByText(/number covered by the candidate/)).toBeVisible();
    expect(GET).toHaveBeenCalledTimes(5);
    expect(screen.getByText(/deleted by 22 Jan 2027/)).toBeVisible();
  });

  it("records what a person saw, and says that nothing follows from it", async () => {
    const { POST } = api(READY);
    const user = userEvent.setup();
    renderAdmin(<IdentityCheck interviewId="iv-1" canDecide />);
    await user.click(await screen.findByRole("button", { name: "Record" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose one");
    await user.click(screen.getByRole("radio", { name: "Different person" }));
    expect(screen.getByText(/changes no score and no status/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Record" }));
    expect(screen.getByText("Write what you saw, or how you made sure.")).toBeVisible();
    expect(POST).not.toHaveBeenCalled();
    await user.type(
      screen.getByRole("textbox", { name: "What you saw, or how you made sure" }),
      "The person in the interview is older",
    );
    await user.click(screen.getByRole("button", { name: "Record" }));
    await waitFor(() =>
      expect(POST).toHaveBeenCalledWith(
        "/api/v1/interviews/{interview_id}/identity-check/decision",
        {
          params: { path: { interview_id: "iv-1" } },
          body: {
            outcome: "different_person",
            method: "photos",
            note: "The person in the interview is older",
          },
        },
      ),
    );
    expect(await screen.findByText(/By Meera Iyer on 23 Dec 2026/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Record it again" })).toBeVisible();
  });

  it("asks for another way when the candidate said no, without holding it against them", async () => {
    api({ ...READY, state: "another_way", refused: ["identity_photo"], photos: [] });
    const user = userEvent.setup();
    renderAdmin(<IdentityCheck interviewId="iv-1" canDecide />);
    expect(await screen.findByText(/says nothing about them/)).toBeVisible();
    // Nothing to compare by photo: the note says how else they made sure.
    expect(screen.queryByRole("radio", { name: "By the photos" })).toBeNull();
    await user.click(screen.getByRole("radio", { name: "Same person" }));
    await user.click(screen.getByRole("button", { name: "Record" }));
    expect(screen.getByText("Write what you saw, or how you made sure.")).toBeVisible();
  });

  it("shows the record without the form to someone who can't decide", async () => {
    api(DECIDED);
    renderAdmin(<IdentityCheck interviewId="iv-1" canDecide={false} />);
    expect(await screen.findByText("Different person")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Record/ })).toBeNull();
  });

  it("shows nothing for an interview that didn't ask for photos", async () => {
    const { GET } = api({ ...READY, state: "off", photos: [] });
    const { container } = renderAdmin(<IdentityCheck interviewId="iv-1" canDecide />);
    await vi.waitFor(() => expect(GET).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
