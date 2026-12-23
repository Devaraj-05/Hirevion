import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import * as api from "./booking-api";
import { OfferedTimes } from "./offered-times";

vi.mock("./booking-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./booking-api")>()),
  listBookingPages: vi.fn(),
  addTimes: vi.fn(),
  removeTime: vi.fn(),
  setPageOpen: vi.fn(),
}));

function page(overrides: Partial<api.BookingPage> = {}): api.BookingPage {
  return {
    id: "p-1",
    job_id: "j-1",
    timezone: "Asia/Kolkata",
    slot_minutes: 45,
    per_time: 2,
    notice_minutes: 120,
    change_minutes: 120,
    book_by: null,
    is_open: true,
    created_at: "2026-12-23T04:30:00Z",
    times: [
      {
        id: "s-1",
        starts_at: "2026-12-24T06:30:00Z",
        ends_at: "2026-12-24T07:15:00Z",
        people: [{ interview_id: "iv-1", name: "Neha Joshi" }],
      },
      {
        id: "s-2",
        starts_at: "2026-12-24T08:30:00Z",
        ends_at: "2026-12-24T09:15:00Z",
        people: [],
      },
    ],
    free: 3,
    choosing: 2,
    no_time: 1,
    ...overrides,
  };
}

beforeEach(() => {
  vi.resetAllMocks();
});

async function manage() {
  await userEvent.click(await screen.findByRole("button", { name: "See the times" }));
  return screen.findByRole("dialog", { name: "Times to choose from" });
}

describe("OfferedTimes", () => {
  it("shows nothing for a job without times, or when they are over", async () => {
    vi.mocked(api.listBookingPages).mockResolvedValue([page({ free: 0, choosing: 0, no_time: 0 })]);
    renderAdmin(<OfferedTimes jobId="j-1" active />);
    await waitFor(() => expect(api.listBookingPages).toHaveBeenCalledWith("j-1"));
    expect(screen.queryByRole("region", { name: "Times to choose from" })).toBeNull();
  });

  it("says how the times fill up, and who can't make any", async () => {
    vi.mocked(api.listBookingPages).mockResolvedValue([page()]);
    renderAdmin(<OfferedTimes jobId="j-1" active />);
    const panel = await screen.findByRole("region", { name: "Times to choose from" });
    expect(panel).toHaveTextContent("Candidates are choosing their time.");
    expect(panel).toHaveTextContent(
      "1 place taken, 3 free; 2 candidates still have to choose. 1 can't make any of them.",
    );
  });

  it("says when everyone has chosen", async () => {
    vi.mocked(api.listBookingPages).mockResolvedValue([page({ choosing: 0, no_time: 0 })]);
    renderAdmin(<OfferedTimes jobId="j-1" active />);
    const panel = await screen.findByRole("region", { name: "Times to choose from" });
    expect(panel).toHaveTextContent("Everyone has chosen a time. 1 place taken, 3 free.");
  });

  it("reads them again when its tab is opened again", async () => {
    vi.mocked(api.listBookingPages).mockResolvedValue([page()]);
    function Tabs() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>
            Open
          </button>
          <OfferedTimes jobId="j-1" active={open} />
        </>
      );
    }
    renderAdmin(<Tabs />);
    await screen.findByRole("region", { name: "Times to choose from" });
    vi.mocked(api.listBookingPages).mockResolvedValue([page({ choosing: 0, no_time: 0 })]);
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(await screen.findByText("Everyone has chosen a time.")).toBeVisible();
  });

  it("names who has a time, and takes back only a free one", async () => {
    vi.mocked(api.listBookingPages).mockResolvedValue([page()]);
    vi.mocked(api.removeTime).mockResolvedValue(page({ times: page().times.slice(0, 1), free: 1 }));
    renderAdmin(<OfferedTimes jobId="j-1" active />);
    const dialog = await manage();
    expect(dialog).toHaveTextContent("Neha Joshi");
    const back = within(dialog).getAllByRole("button", { name: /^Take back/ });
    expect(back).toHaveLength(1);
    await userEvent.click(back[0] as HTMLElement);
    await waitFor(() => expect(api.removeTime).toHaveBeenCalledWith("p-1", "s-2"));
    await waitFor(() =>
      expect(within(dialog).queryByRole("button", { name: /^Take back/ })).toBeNull(),
    );
  });

  it("adds a time, and stops the choosing", async () => {
    vi.mocked(api.listBookingPages).mockResolvedValue([page()]);
    vi.mocked(api.addTimes).mockResolvedValue(page({ no_time: 0 }));
    vi.mocked(api.setPageOpen).mockResolvedValue(page({ is_open: false }));
    renderAdmin(<OfferedTimes jobId="j-1" active />);
    const dialog = await manage();
    await userEvent.type(within(dialog).getByLabelText("Add a time"), "2026-12-28T18:00");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    await waitFor(() =>
      expect(api.addTimes).toHaveBeenCalledWith("p-1", [
        new Date("2026-12-28T18:00").toISOString(),
      ]),
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Stop choosing" }));
    await waitFor(() => expect(api.setPageOpen).toHaveBeenCalledWith("p-1", false));
    expect(
      await within(dialog).findByRole("button", { name: "Let them choose again" }),
    ).toBeVisible();
  });
});
