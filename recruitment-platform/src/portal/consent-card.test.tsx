import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { type ConsentRecord, withdrawConsent } from "./api";
import { ConsentCard, effectsOf } from "./consent-card";

vi.mock("./api", () => ({ withdrawConsent: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const item = (purpose: string, over: Partial<ConsentRecord["items"][number]> = {}) => ({
  purpose,
  text: `What ${purpose} is for`,
  group: "record",
  required: false,
  accepted: true,
  withdrawn: false,
  ...over,
});

const RECORD: ConsentRecord = {
  interview_id: "iv-1",
  interview_reference: "IV-0042",
  job_title: "Backend Engineer",
  interview_status: "completed",
  asked_at: "2026-12-20T09:30:00Z",
  basis: "per_purpose",
  locale: "en-IN",
  notice_version: "2026-12-23",
  policies: { privacy: "2026-12-23", recording: "2026-10-09" },
  changed_policies: ["recording"],
  items: [
    item("microphone", { group: "hold", required: true }),
    item("video", { required: true }),
    item("audio", { accepted: false }),
  ],
  can_withdraw: true,
  withdrawn_at: null,
  effects: { deleted: null, asked: [], not_deleted: null, request: null },
};

beforeEach(() => {
  vi.mocked(withdrawConsent).mockReset();
});

describe("ConsentCard", () => {
  it("shows each answer with the words and the policy version it was given under", () => {
    renderWithIntl(<ConsentCard record={RECORD} />);
    const rows = screen.getAllByRole("listitem");
    expect(within(rows[0] as HTMLElement).getByText("Agreed")).toBeVisible();
    expect(within(rows[0] as HTMLElement).getByText("What microphone is for")).toBeVisible();
    expect(within(rows[2] as HTMLElement).getByText("You said no")).toBeVisible();
    expect(within(rows[2] as HTMLElement).queryByRole("button")).toBeNull();
    expect(screen.getByRole("link", { name: "Recording policy" })).toHaveAttribute(
      "href",
      "/notices/recording?version=2026-10-09",
    );
    expect(screen.getByText("(changed since)")).toBeVisible();
  });

  it("says what taking a recording back does, then does it and says what happened", async () => {
    vi.mocked(withdrawConsent).mockResolvedValue({
      ok: true,
      record: {
        ...RECORD,
        items: RECORD.items.map((one) =>
          one.purpose === "video" ? { ...one, accepted: false, withdrawn: true } : one,
        ),
        withdrawn_at: "2026-12-23T04:00:00Z",
        effects: {
          deleted: { purposes: ["video"], recordings: 1, files: 214, pictures: 2 },
          asked: [],
          not_deleted: null,
          request: null,
        },
      },
    });
    const user = userEvent.setup();
    renderWithIntl(<ConsentCard record={RECORD} />);
    await user.click(screen.getByRole("button", { name: "Take back: Camera recording" }));
    const dialog = screen.getByRole("dialog", { name: "Take back: Camera recording?" });
    expect(within(dialog).getByText(/deleted at once/)).toBeVisible();
    expect(withdrawConsent).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Take it back" }));
    expect(withdrawConsent).toHaveBeenCalledWith("iv-1", ["video"]);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Deleted: Camera recording (1 recording, 2 still pictures).",
    );
    expect(screen.getByText("Taken back")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Take back: Camera recording" })).toBeNull();
  });

  it("takes everything agreed back in one step, and leaves what was refused alone", async () => {
    vi.mocked(withdrawConsent).mockResolvedValue({ ok: false, reason: "unavailable" });
    const user = userEvent.setup();
    renderWithIntl(<ConsentCard record={RECORD} />);
    await user.click(screen.getByRole("button", { name: "Take everything back" }));
    const dialog = screen.getByRole("dialog", { name: "Take back: everything?" });
    await user.click(within(dialog).getByRole("button", { name: "Take it back" }));
    expect(withdrawConsent).toHaveBeenCalledWith("iv-1", ["microphone", "video"]);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Nothing has changed");
    expect(screen.queryByText("Taken back")).toBeNull();
  });

  it("can't take back while the interview runs, and says why", () => {
    renderWithIntl(
      <ConsentCard record={{ ...RECORD, interview_status: "in_progress", can_withdraw: false }} />,
    );
    expect(screen.getByText(/Your interview is under way/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Take back: Microphone" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Take everything back" })).toBeNull();
  });

  it("knows what each kind of withdrawal leads to", () => {
    expect(effectsOf(["microphone"], RECORD, true)).toEqual(["blocks"]);
    expect(effectsOf(["audio"], RECORD, true)).toEqual(["off"]);
    expect(effectsOf(["video"], RECORD, false)).toEqual(["deletes", "lawful"]);
    expect(effectsOf(["microphone", "video"], RECORD, false)).toEqual([
      "deletes",
      "asks",
      "lawful",
    ]);
  });
});
