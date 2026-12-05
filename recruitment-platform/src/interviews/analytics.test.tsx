import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import * as api from "./analytics-api";
import { InterviewAnalyticsPanel } from "./analytics-panel";
import * as proctoring from "./proctoring-api";
import * as gate from "./use-evaluation-gate";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./analytics-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./analytics-api")>()),
  getInterviewAnalytics: vi.fn(),
}));
vi.mock("./use-evaluation-gate", () => ({ useEvaluationGate: vi.fn() }));
vi.mock("./proctoring-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./proctoring-api")>()),
  getEvidence: vi.fn(),
}));

const picture = (id: string, eventId: string, ref: Record<string, unknown>) => ({
  id,
  event_id: eventId,
  kind: "screenshot",
  origin: "server" as const,
  url: `https://storage.example/${id}.jpg?sp=r`,
  content_type: "image/jpeg",
  bytes: 1000,
  sha256: "a".repeat(64),
  window_start: null,
  window_end: null,
  ref,
  created_at: "2026-11-21T10:22:05Z",
});

const question = (position: number, fields: Partial<api.AnalyticsQuestion>) => ({
  id: `q-${position}`,
  position,
  kind: "main",
  skill: "Redis",
  difficulty: "easy",
  text: `Question ${position} about Redis?`,
  status: "answered",
  asked_ms: position * 60_000,
  thinking_ms: 4_000,
  speaking_ms: 20_000,
  words: 50,
  quality: "partial",
  score: 6.5,
  ...fields,
});

const ANALYTICS: api.InterviewAnalytics = {
  interview_id: "iv-1",
  status: "evaluated",
  planned_minutes: 30,
  started_at: "2026-11-21T10:17:05Z",
  ended_at: "2026-11-21T10:29:45Z",
  duration_ms: 760_000,
  overall: 7.2,
  communication: 6.8,
  questions: [
    question(0, { kind: "introduction", skill: null, difficulty: null, score: null }),
    question(1, { score: 8.1 }),
    question(2, { status: "skipped", score: null }),
  ],
  skills: [
    {
      skill: "Redis",
      required: true,
      covered: true,
      asked: 2,
      answered: 1,
      planned: 2,
      dropped: false,
      score: 7.5,
    },
    {
      skill: "Kafka",
      required: false,
      covered: false,
      asked: 0,
      answered: 0,
      planned: 1,
      dropped: false,
      score: null,
    },
  ],
  speech: {
    candidate_ms: 120_000,
    ai_ms: 180_000,
    words: 300,
    words_per_minute: 150,
    median_response_ms: 4_000,
    long_pauses: 1,
    fillers: { um: 3 },
    fillers_per_100_words: 1,
    candidate_share: 0.4,
    pace_unreliable: false,
    repeated_phrases: [{ phrase: "the thing is", count: 4 }],
  },
  integrity: {
    counts: { INFO: 1, WARNING: 0, CRITICAL: 2 },
    events: [
      {
        id: "e-1",
        event: "PROCESS_INVENTORY",
        severity: "INFO",
        source: "native",
        offset_ms: 1_000,
        duration_ms: null,
        review: null,
      },
      {
        id: "e-2",
        event: "PHONE_DETECTED",
        severity: "CRITICAL",
        source: "third_eye",
        offset_ms: 300_000,
        duration_ms: 2_000,
        review: "confirmed",
      },
      {
        id: "e-3",
        event: "BLOCKED_PROCESS_DETECTED",
        severity: "CRITICAL",
        source: "native",
        offset_ms: 10_000,
        duration_ms: null,
        review: null,
      },
    ],
    inventory: {
      offset_ms: 1_000,
      count: 3,
      windows: ["chrome.exe"],
      processes: [
        {
          name: "chrome.exe",
          path: "C:\\c.exe",
          publisher: "Google LLC",
          window_titles: ["Inbox"],
        },
        { name: "svchost.exe", path: "C:\\s.exe", publisher: null, window_titles: [] },
        { name: "svchost.exe", path: "C:\\s.exe", publisher: null, window_titles: [] },
      ],
    },
  },
};

function revealed(value: boolean, loaded = true) {
  vi.mocked(gate.useEvaluationGate).mockReturnValue({
    revealed: value,
    loaded,
    failed: false,
    progress: { saved: 1, total: 3 },
  });
}

beforeEach(() => {
  vi.mocked(api.getInterviewAnalytics).mockResolvedValue(ANALYTICS);
  revealed(true);
});

describe("InterviewAnalyticsPanel", () => {
  it("shows the scores per skill and per question once the reviewer may see them", async () => {
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    expect(await screen.findByText("Score per skill")).toBeInTheDocument();
    expect(screen.getByText("7.2 / 10")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Redis: 7.5 out of 10" })).toBeInTheDocument();
    expect(screen.getByText("Not covered")).toBeInTheDocument();
    // Answered questions only: the skipped one has no column.
    expect(screen.getByRole("button", { name: "Question 1: 8.1" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Question 2:/ })).not.toBeInTheDocument();
  });

  it("shows the AI's numbers without asking the reviewer to score first (C8-19)", async () => {
    // Owner, 2026-12-04: the scores show at once; nothing asks the reviewer to score first.
    revealed(false);
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    expect(await screen.findByText("Score per skill")).toBeInTheDocument();
    expect(screen.queryByText(/1 of 3 scored/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show the scores without scoring" })).toBeNull();
    // Until the evaluation has loaded, no AI number shows.
    expect(screen.queryByText("7.2 / 10")).not.toBeInTheDocument();
    // What isn't a score shows: speech and timing.
    expect(screen.getByText("150 words a minute")).toBeInTheDocument();
    expect(screen.getByText("“the thing is” ×4")).toBeInTheDocument();
  });

  it("draws the proctoring events on the timeline and groups the processes", async () => {
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    const phone = await screen.findByRole("button", {
      name: "Phone detected · 5 min 0 s · confirmed by a reviewer",
    });
    expect(phone).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Apps running when monitoring started/ }),
    ).toBeNull();
    expect(
      screen.getByText("3 processes were running when monitoring started"),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByText("Show every process"));
    const table = screen.getByRole("table", { name: "Processes running when monitoring started" });
    expect(within(table).getByText("svchost.exe ×2")).toBeInTheDocument();
    expect(within(table).getByText("Google LLC")).toBeInTheDocument();
  });

  it("says when the stored speech times can't give a pace", async () => {
    vi.mocked(api.getInterviewAnalytics).mockResolvedValue({
      ...ANALYTICS,
      speech: { ...ANALYTICS.speech, words_per_minute: null, pace_unreliable: true },
    });
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    expect(await screen.findByText("Not measured")).toBeInTheDocument();
    expect(screen.getByText(/too short to give a pace/)).toBeInTheDocument();
  });

  it("leaves out the integrity part for a reader who may not see proctoring", async () => {
    vi.mocked(api.getInterviewAnalytics).mockResolvedValue({ ...ANALYTICS, integrity: null });
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    expect(await screen.findByText("Score per skill")).toBeInTheDocument();
    expect(screen.queryByText("Integrity")).not.toBeInTheDocument();
  });

  it("names the question a column stands for when it is hovered or focused", async () => {
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    const column = await screen.findByRole("button", { name: "Question 1: 8.1" });
    await userEvent.hover(column);
    const detail = screen.getByRole("status", { name: "Question details" });
    expect(within(detail).getByText("Question 1 about Redis?")).toBeInTheDocument();
  });

  it("shows neither the scores nor the skip button while the reviewer's scores load", async () => {
    revealed(false, false);
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    expect(await screen.findByText("Score per skill")).toBeInTheDocument();
    expect(screen.queryByText("7.2 / 10")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show the scores without scoring" })).toBeNull();
  });

  it("places the events along the planned length when the interview has no end", async () => {
    vi.mocked(api.getInterviewAnalytics).mockResolvedValue({
      ...ANALYTICS,
      ended_at: null,
      duration_ms: null,
    });
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    expect(
      await screen.findByRole("button", {
        name: "Phone detected · 5 min 0 s · confirmed by a reviewer",
      }),
    ).toBeInTheDocument();
  });

  it("shows the evidence pictures only when asked, each with its event and source", async () => {
    vi.mocked(proctoring.getEvidence).mockResolvedValue({
      items: [
        picture("p-1", "e-2", {}),
        picture("p-2", "e-3", { capture: "screen", status: "issued" }),
        { ...picture("p-3", "e-3", {}), kind: "process_metadata", url: null, content_type: null },
      ],
    });
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    await screen.findByText("Score per skill");
    expect(proctoring.getEvidence).not.toHaveBeenCalled(); // viewing it is audited: only on request
    await userEvent.click(screen.getByRole("button", { name: "Show the evidence pictures" }));
    const gallery = await screen.findByRole("list", { name: "Evidence pictures" });
    const tiles = within(gallery).getAllByRole("listitem");
    expect(tiles).toHaveLength(2); // the process list isn't a picture
    const [first, second] = tiles as [HTMLElement, HTMLElement];
    // In time order: the blocked app at 10 s, then the phone at 5 min.
    expect(within(first).getByText("Blocked application running")).toBeInTheDocument();
    expect(within(first).getByText("Screen · 0 min 10 s")).toBeInTheDocument();
    expect(within(second).getByText("Phone camera · 5 min 0 s")).toBeInTheDocument();
    expect(within(second).getByText("Confirmed by a reviewer")).toBeInTheDocument();
    // C8-19: a click enlarges it, with its event, and a way to the next one and to a new tab.
    await userEvent.click(within(second).getByRole("button", { name: /^Enlarge the/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Picture 2 of 2")).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Open in a new tab" })).toHaveAttribute(
      "href",
      "https://storage.example/p-1.jpg?sp=r",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Previous" }));
    expect(within(dialog).getByText("Picture 1 of 2")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    // The filter keeps one kind of event.
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Event" }), [
      "PHONE_DETECTED",
    ]);
    expect(within(gallery).getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByText("1 of 2 events")).toBeInTheDocument();
  });

  it("shows a look-away's screen, webcam and phone in one row, in that order (C8-20)", async () => {
    vi.mocked(api.getInterviewAnalytics).mockResolvedValue({
      ...ANALYTICS,
      integrity: {
        ...(ANALYTICS.integrity as NonNullable<typeof ANALYTICS.integrity>),
        events: [
          {
            id: "e-9",
            event: "GAZE_DEVIATION",
            severity: "WARNING",
            source: "camera",
            offset_ms: 401_000,
            duration_ms: 12_000,
            review: null,
          },
        ],
      },
    });
    vi.mocked(proctoring.getEvidence).mockResolvedValue({
      items: [
        picture("p-7", "e-9", { capture: "third_eye", status: "uploaded" }),
        picture("p-5", "e-9", { capture: "camera", status: "issued" }),
        picture("p-6", "e-9", { capture: "screen", status: "issued" }),
      ],
    });
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" part="integrity" />);
    const gallery = await screen.findByRole("list", { name: "Evidence pictures" });
    const [row] = within(gallery).getAllByRole("listitem");
    if (!row) throw new Error("no row");
    expect(within(gallery).getAllByRole("listitem")).toHaveLength(1);
    expect(within(row).getByText("Looking away")).toBeInTheDocument();
    expect(within(row).getByText("Warning")).toBeInTheDocument();
    const captions = within(row)
      .getAllByRole("figure")
      .map((figure) => figure.textContent);
    expect(captions).toEqual([
      "Screen · 6 min 41 s",
      "Webcam · 6 min 41 s",
      "Phone camera · 6 min 41 s",
    ]);
  });

  it("loads the pictures at once in the Integrity tab, where opening it is the audited look", async () => {
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" part="integrity" />);
    expect(await screen.findByRole("list", { name: "Evidence pictures" })).toBeInTheDocument();
    expect(proctoring.getEvidence).toHaveBeenCalledOnce();
    expect(screen.queryByText("Score per skill")).not.toBeInTheDocument();
  });

  it("says when a picture can't be loaded instead of showing a broken image", async () => {
    vi.mocked(proctoring.getEvidence).mockResolvedValue({
      items: [picture("p-2", "e-3", { capture: "camera", status: "issued" })],
    });
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Show the evidence pictures" }),
    );
    const image = await screen.findByRole("img", { name: /Webcam picture/ });
    image.dispatchEvent(new Event("error"));
    expect(
      await screen.findByText("Couldn't load the picture. It may never have been uploaded."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Load the pictures again" })).toBeNull();
  });

  it("says when the links expired and loads fresh ones only when asked", async () => {
    vi.mocked(proctoring.getEvidence)
      .mockResolvedValueOnce({ items: [picture("p-2", "e-3", { capture: "screen" })] })
      .mockResolvedValueOnce({
        items: [
          {
            ...picture("p-2", "e-3", { capture: "screen" }),
            url: "https://storage.example/fresh.jpg",
          },
        ],
      });
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Show the evidence pictures" }),
    );
    const image = await screen.findByRole("img", { name: /Screen picture/ });
    const later = Date.now() + 6 * 60_000; // past the links' five minutes
    const clock = vi.spyOn(Date, "now").mockReturnValue(later);
    image.dispatchEvent(new Event("error"));
    expect(await screen.findByText("The link has expired")).toBeInTheDocument();
    expect(proctoring.getEvidence).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Load the pictures again" }));
    const fresh = await screen.findByRole("img", { name: /Screen picture/ });
    expect(fresh).toHaveAttribute("src", "https://storage.example/fresh.jpg");
    expect(proctoring.getEvidence).toHaveBeenCalledTimes(2);
    expect(screen.queryByText("The link has expired")).toBeNull();
    clock.mockRestore();
  });

  it("counts the snapshots that were asked for but never sent, and puts untimed pictures last", async () => {
    vi.mocked(proctoring.getEvidence).mockResolvedValue({
      items: [
        picture("p-9", "e-unknown", { capture: "screen", status: "issued" }),
        picture("p-1", "e-2", {}),
        {
          ...picture("p-5", "e-2", { capture: "screen", status: "requested" }),
          url: null,
          content_type: null,
        },
      ],
    });
    renderAdmin(<InterviewAnalyticsPanel interviewId="iv-1" />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Show the evidence pictures" }),
    );
    const gallery = await screen.findByRole("list", { name: "Evidence pictures" });
    const [first, second] = within(gallery).getAllByRole("listitem") as [HTMLElement, HTMLElement];
    expect(within(first).getByText("Phone detected")).toBeInTheDocument();
    expect(within(second).getByText("Proctoring event")).toBeInTheDocument();
    expect(
      screen.getByText("1 more snapshot was asked for, but the desktop never sent it."),
    ).toBeInTheDocument();
  });
});
