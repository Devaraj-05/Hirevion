import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as proctoring from "@/interviews/proctoring-api";
import * as review from "@/review/api";
import { renderAdmin } from "@/test/render";
import { APP_RECORDS } from "./api";
import { ProctoringEvents } from "./events";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/review/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/review/api")>()),
  getProctoringEvents: vi.fn(),
}));
vi.mock("@/interviews/proctoring-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/proctoring-api")>()),
  reviewEvent: vi.fn(),
  getEvidence: vi.fn(),
}));

const START = "2026-12-06T04:30:00Z";
const at = (seconds: number) => new Date(Date.parse(START) + seconds * 1000).toISOString();

const EVENT = (id: string, kind: string, seconds: number, extra = {}): proctoring.ProctorEvent =>
  ({
    id,
    seq: 1,
    event: kind,
    source: "camera",
    origin: "client",
    severity: "CRITICAL",
    started_at: at(seconds),
    duration_ms: null,
    ongoing: false,
    phase: null,
    confidence: null,
    details: {},
    review_status: "pending",
    policy_version: 1,
    evidence_count: 0,
    review: null,
    ...extra,
  }) as proctoring.ProctorEvent;

const LOOK = (id: string, seconds: number, direction: string, ms: number, extra = {}) =>
  EVENT(id, "GAZE_DEVIATION", seconds, {
    severity: "WARNING",
    duration_ms: ms,
    details: { direction },
    ...extra,
  });

const PICTURE = (id: string, eventId: string | null, capture: string): proctoring.EvidenceItem =>
  ({
    id,
    event_id: eventId,
    kind: "snapshot",
    origin: "client",
    url: `https://files.example.test/${id}.png`,
    content_type: "image/png",
    bytes: 100,
    sha256: null,
    window_start: null,
    window_end: null,
    ref: { capture },
    created_at: at(331),
  }) as proctoring.EvidenceItem;

const PAGE = (events: proctoring.ProctorEvent[], extra = {}) =>
  ({
    interview_id: "iv-2",
    session: null,
    status: null,
    counts: { CRITICAL: 0, WARNING: 0, INFO: 0 },
    events,
    next_cursor: null,
    ...extra,
  }) as unknown as review.ProctoringEvents;

function show(props: Partial<Parameters<typeof ProctoringEvents>[0]> = {}) {
  const onJump = vi.fn();
  renderAdmin(
    <ProctoringEvents
      id="iv-2"
      anchor={START}
      canReview
      onJump={onJump}
      hidden={APP_RECORDS}
      {...props}
    />,
  );
  return { onJump };
}

beforeEach(() => {
  vi.mocked(review.getProctoringEvents).mockReset().mockResolvedValue(PAGE([]));
  vi.mocked(proctoring.getEvidence).mockReset().mockResolvedValue({ items: [] });
  vi.mocked(proctoring.reviewEvent)
    .mockReset()
    .mockResolvedValue(EVENT("e-1", "X", 0));
});

describe("ProctoringEvents", () => {
  it("shows the worst first, each kind once with its moments", async () => {
    vi.mocked(review.getProctoringEvents).mockResolvedValue(
      PAGE([
        EVENT("e-0", "APPLICATION_OPENED", 1, { severity: "INFO" }),
        LOOK("e-1", 60, "left", 4_000),
        LOOK("e-2", 240, "down", 12_000),
        EVENT("e-3", "PHONE_DETECTED", 600),
      ]),
    );
    show({ canReview: false });
    const headings = await screen.findAllByRole("heading", { level: 4 });
    expect(headings.map((heading) => heading.textContent)).toEqual([
      "Phone detected",
      "Looking away",
    ]);
    expect(screen.getByText("once")).toBeVisible();
    expect(screen.getByText("2 times")).toBeVisible();
    const looks = within(screen.getByRole("list", { name: "Looking away" })).getAllByRole(
      "listitem",
    );
    expect(looks[0]).toHaveTextContent("Looked left");
    expect(looks[1]).toHaveTextContent("Looked down");
    expect(looks[1]).toHaveTextContent("12 s");
    // Somebody who can't review isn't offered it.
    expect(screen.queryByRole("button", { name: "Review" })).toBeNull();
  });

  it("shows an event's pictures inside it: the screen, the main camera and the side camera", async () => {
    vi.mocked(review.getProctoringEvents).mockResolvedValue(
      PAGE([LOOK("e-1", 330, "left", 8_000, { evidence_count: 2 }), LOOK("e-2", 400, "up", 2_000)]),
    );
    vi.mocked(proctoring.getEvidence).mockResolvedValue({
      items: [PICTURE("p-2", "e-1", "camera"), PICTURE("p-1", "e-1", "screen")],
    });
    show();
    const looks = await screen.findByRole("list", { name: "Looking away" });
    const [left, up] = within(looks).getAllByRole("listitem") as HTMLElement[];
    const tiles = within(left as HTMLElement).getAllByRole("figure");
    expect(tiles.map((tile) => tile.querySelector("figcaption")?.textContent)).toEqual([
      "Screen",
      "Main camera",
      "Side camera",
    ]);
    expect(within(tiles[0] as HTMLElement).getByRole("img")).toHaveAttribute(
      "src",
      "https://files.example.test/p-1.png",
    );
    expect(tiles[2]).toHaveTextContent("Not captured");
    // Without a picture the event is one line, not three empty boxes.
    expect(within(up as HTMLElement).queryByRole("figure")).toBeNull();
    expect(up).toHaveTextContent("No pictures");

    await userEvent.click(
      within(left as HTMLElement).getByRole("button", {
        name: "Enlarge the Main camera picture at 5:30",
      }),
    );
    const lightbox = await screen.findByRole("dialog", { name: "Looked left" });
    expect(within(lightbox).getByRole("img")).toHaveAttribute(
      "src",
      "https://files.example.test/p-2.png",
    );
    expect(lightbox).toHaveTextContent("Picture 2 of 2");
  });

  it("plays the conversation from an event, and reviews it with a reason", async () => {
    const user = userEvent.setup();
    vi.mocked(review.getProctoringEvents).mockResolvedValue(
      PAGE([
        EVENT("e-1", "PHONE_DETECTED", 150),
        LOOK("e-2", 40, "left", 1_000, {
          review_status: "false_positive",
          review: {
            outcome: "false_positive",
            reason: "A second monitor.",
            reviewer_id: "u",
            reviewed_at: START,
          },
        }),
      ]),
    );
    const { onJump } = show();
    await user.click(await screen.findByRole("button", { name: "Play from 2:30: Phone detected" }));
    expect(onJump).toHaveBeenCalledWith(150_000);
    // A dismissed event stays, marked, with its reason.
    expect(screen.getByText("False positive")).toBeVisible();
    expect(screen.getByText(/A second monitor\./)).toBeVisible();
    const [reviewPhone] = screen.getAllByRole("button", { name: "Review" });
    await user.click(reviewPhone as HTMLElement);
    await user.type(screen.getByLabelText("Why?"), "Clearly a phone.");
    await user.click(screen.getByRole("button", { name: "Save review" }));
    await waitFor(() =>
      expect(proctoring.reviewEvent).toHaveBeenCalledWith(
        "iv-2",
        "e-1",
        "confirmed",
        "Clearly a phone.",
      ),
    );
    await waitFor(() => expect(screen.queryByLabelText("Why?")).toBeNull());
  });

  it("reviews an app's repeated alerts together, since they share a row", async () => {
    const user = userEvent.setup();
    const blocked = (id: string, name: string) =>
      EVENT(id, "BLOCKED_PROCESS_DETECTED", 20, { source: "native", details: { name } });
    vi.mocked(review.getProctoringEvents).mockResolvedValue(
      PAGE([
        blocked("e-4", "ChatGPT.exe"),
        blocked("e-5", "ChatGPT.exe"),
        blocked("e-6", "claude.exe"),
      ]),
    );
    show();
    const buttons = await screen.findAllByRole("button", { name: "Review" });
    const rows = buttons.map((button) => button.closest("li") as HTMLElement);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("ChatGPT.exe");
    expect(rows[0]).toHaveTextContent("2 alerts");
    expect(rows[1]).not.toHaveTextContent("alerts");
    await user.click(within(rows[0] as HTMLElement).getByRole("button", { name: "Review" }));
    expect(rows[0]).toHaveTextContent("This goes for all 2 alerts.");
    await user.type(screen.getByLabelText("Why?"), "It was open.");
    await user.click(screen.getByRole("button", { name: "Save review" }));
    await waitFor(() => expect(proctoring.reviewEvent).toHaveBeenCalledTimes(2));
    expect(vi.mocked(proctoring.reviewEvent).mock.calls.map(([, id]) => id)).toEqual([
      "e-4",
      "e-5",
    ]);
  });

  it("shows the first three of a kind and the rest on request", async () => {
    const user = userEvent.setup();
    vi.mocked(review.getProctoringEvents).mockResolvedValue(
      PAGE([1, 2, 3, 4, 5].map((n) => EVENT(`e-${n}`, "PHONE_DETECTED", n * 60))),
    );
    show({ canReview: false });
    expect(await screen.findByText("5 times")).toBeVisible();
    expect(screen.getAllByRole("button", { name: /^Play from .*: Phone detected/ })).toHaveLength(
      3,
    );
    await user.click(screen.getByRole("button", { name: "Show 2 more" }));
    expect(screen.getAllByRole("button", { name: /^Play from .*: Phone detected/ })).toHaveLength(
      5,
    );
    expect(screen.queryByRole("button", { name: /^Show \d more/ })).toBeNull();
  });

  it("reads every page before it puts the worst first", async () => {
    vi.mocked(review.getProctoringEvents).mockImplementation(async (_id, cursor) =>
      cursor
        ? PAGE([EVENT("e-late", "PHONE_DETECTED", 900)])
        : PAGE([LOOK("e-first", 10, "left", 1_000)], { next_cursor: "page-2" }),
    );
    show();
    const headings = await screen.findAllByRole("heading", { level: 4 });
    expect(headings.map((heading) => heading.textContent)).toEqual([
      "Phone detected",
      "Looking away",
    ]);
    expect(review.getProctoringEvents).toHaveBeenLastCalledWith("iv-2", "page-2");
  });

  it("never says nothing happened when it couldn't find out", async () => {
    const user = userEvent.setup();
    vi.mocked(review.getProctoringEvents).mockRejectedValueOnce(new Error("offline"));
    show();
    expect(await screen.findByText(/The events couldn't be loaded/)).toBeVisible();
    expect(screen.queryByText("No proctoring events were recorded.")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No proctoring events were recorded.")).toBeVisible();
  });

  it("says when a later page is missing, and doesn't ask for it over and over", async () => {
    vi.mocked(review.getProctoringEvents).mockImplementation(async (_id, cursor) => {
      if (cursor) throw new Error("offline");
      return PAGE([EVENT("e-1", "PHONE_DETECTED", 10)], { next_cursor: "page-2" });
    });
    show();
    expect(await screen.findByText(/Some events couldn't be loaded/)).toBeVisible();
    expect(screen.getByRole("heading", { level: 4, name: "Phone detected" })).toBeVisible();
    expect(review.getProctoringEvents).toHaveBeenCalledTimes(2);
  });

  it("keeps the events when the pictures can't be loaded, and claims nothing about them", async () => {
    vi.mocked(review.getProctoringEvents).mockResolvedValue(
      PAGE([LOOK("e-1", 60, "left", 4_000, { evidence_count: 2 })]),
    );
    vi.mocked(proctoring.getEvidence).mockRejectedValue(new Error("offline"));
    show();
    const looks = await screen.findByRole("list", { name: "Looking away" });
    expect(screen.getByText(/The pictures couldn't be loaded/)).toBeVisible();
    expect(looks).not.toHaveTextContent("No pictures");
  });

  it("marks a picture that fails, and keeps those no event explains for the end", async () => {
    vi.mocked(review.getProctoringEvents).mockResolvedValue(
      PAGE([EVENT("e-1", "PHONE_DETECTED", 60)]),
    );
    vi.mocked(proctoring.getEvidence).mockResolvedValue({
      items: [PICTURE("p-9", null, "screen"), PICTURE("p-1", "e-1", "camera")],
    });
    show();
    const headings = await screen.findAllByRole("heading", { level: 4 });
    expect(headings.map((heading) => heading.textContent)).toEqual([
      "Phone detected",
      "Other pictures",
    ]);
    fireEvent.error(screen.getByRole("img", { name: "Main camera at 1:00: Phone detected" }));
    expect(await screen.findByText("Couldn't load the picture")).toBeVisible();
  });
});
