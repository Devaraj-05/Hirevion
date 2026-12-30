import { useEffect, useMemo, useState } from "react";
import { useTranslations } from "use-intl";
import { type LiveHelp, LiveHelpContext } from "../help/provider";
import type { Health } from "../interview/health";
import type { StageNotice } from "../interview/notices";
import type { Connection } from "../interview/speech";
import type { Line } from "../interview/transcript";
import type { HelpRequest, Profile, Question, VoiceState } from "../native/commands";
import { CodingConsole } from "../screens/coding-console";
import { CompletedScreen } from "../screens/completed";
import { mediaSource, type VideoSource } from "../screens/interview/camera-tile";
import { EndDialog } from "../screens/interview/end-dialog";
import type { Lost } from "../screens/interview/voice-lost";
import { InterviewStage } from "../screens/interview-stage";
import { Shell } from "../screens/shell";
import { PrepareGallery } from "./gallery-prepare";

/**
 * The interview screen's looks, one state per `#/gallery?state=…`, for checking them by eye and
 * in Playwright (debug builds only, see App): the live screen needs a LiveKit room. The people,
 * job and cameras here are synthetic; the coding console is the real one, on
 * a stand-in for the Rust side (C8-42: a hand-drawn console here once hid how the real one looked).
 */
const TITLE = "Acme Talent · Backend Engineer";

const ask = (index: number, text: string, workspace: Question["workspace"] = "none"): Question => ({
  id: `q-${index}`,
  index,
  text,
  type: "technical",
  time_limit_seconds: null,
  workspace,
  languages: workspace === "code" ? ["python", "sql"] : [],
});
const LAG = ask(3, "What would you do when a report needs data fresher than the lag allows?");
const LONG_QUESTION = ask(
  4,
  `You mentioned that your team moved the monthly reports to read replicas and that you watched the lag in Grafana. Imagine the finance team now needs a report that must include every payment made up to the minute it runs, during the busiest hour of the month, while the primary is already close to its limit.

Walk me through how you would decide between reading from the primary, waiting for the replicas to catch up, or building something else. Please cover how you would keep the ledger's own writes safe, what you would tell the finance team if the answer has to wait, and how you would find out afterwards whether your choice was the right one.`,
);
const CODE = ask(
  5,
  "Write merge_intervals(rows) that merges overlapping [start, end] pairs and returns them sorted.\nExample: [[1, 3], [2, 6], [8, 9]] gives [[1, 6], [8, 9]].",
  "code",
);
/** Answers the console's calls outside Tauri, as the server would. */
function standInForRust() {
  const host = window as unknown as { __TAURI_INTERNALS__?: unknown };
  if (host.__TAURI_INTERNALS__) return;
  const asked = new Date(Date.now() - 28_000).toISOString();
  host.__TAURI_INTERNALS__ = {
    invoke: async (_command: string, args?: { action?: string }) => {
      if (args?.action === "coding_run") {
        return {
          status: "ran",
          error: "",
          printed: "",
          examples: [
            {
              name: "The example",
              args: "[[2, 7, 11], 9]",
              expected: "[0, 1]",
              status: "passed",
              got: "[0, 1]",
              error: "",
            },
            {
              name: "No pair",
              args: "[[1, 2], 9]",
              expected: "[]",
              status: "wrong",
              got: "null",
              error: "",
            },
          ],
        };
      }
      if (args?.action !== "coding") {
        return { saved_at: new Date().toISOString(), server_offset_ms: 0 };
      }
      return {
        question: {
          question_id: CODE.id,
          text: CODE.text,
          languages: CODE.languages,
          starter_code: { python: STARTER },
          time_limit_seconds: 900,
          asked_at: asked,
          draft: null,
          examples: [{ name: "The example", args: "[[2, 7, 11], 9]", expected: "[0, 1]" }],
        },
      };
    },
    transformCallback: () => 0,
  };
}

const CONVERSATION: Line[] = [
  {
    id: "1",
    speaker: "interviewer",
    final: true,
    text: "Hello Meera, thanks for joining. This interview is monitored and recorded. Shall we begin?",
  },
  { id: "2", speaker: "candidate", final: true, text: "Yes, I'm ready." },
  {
    id: "3",
    speaker: "interviewer",
    final: true,
    text: "Your resume mentions moving reporting queries to PostgreSQL read replicas. What problem were you solving, and how did you check the replicas kept up?",
  },
  {
    id: "4",
    speaker: "candidate",
    final: true,
    text: "The ledger's monthly reports were locking the primary. We moved them to two replicas and watched replication lag in Grafana, alerting past five seconds.",
  },
  {
    id: "5",
    speaker: "interviewer",
    final: true,
    text: "What would you do when a report needs data fresher than the lag allows?",
  },
];

const LONG: Line[] = [
  ...CONVERSATION,
  ...Array.from(
    { length: 8 },
    (_, n): Line => ({
      id: `x${n}`,
      speaker: n % 2 ? "candidate" : "interviewer",
      final: true,
      text:
        n % 2
          ? "I'd route that one query to the primary behind a feature flag, with a timeout, and keep the rest on the replicas."
          : "How would you keep a Redis cache consistent with the ledger when a payment is refunded?",
    }),
  ),
];

const HELP_WORDS: HelpRequest["messages"] = [
  {
    id: "h1",
    sender: "candidate",
    author: null,
    text: "I can't hear the interviewer since the last question.",
    sent_at: "2026-12-23T10:32:00+05:30",
  },
  {
    id: "h2",
    sender: "team",
    author: "Priya Nair",
    text: "Hello Meera, I'm here. Please open Windows Settings, then Sound, and check that your headset is chosen under Output. Take your time: your interview is waiting.",
    sent_at: "2026-12-23T10:33:00+05:30",
  },
];

/** The Help window's data without a server. */
function useGalleryHelp(look: Look["help"]): LiveHelp {
  const [open, setOpen] = useState(look?.open ?? false);
  return useMemo(() => {
    const until = look?.waits ? "2026-12-23T10:42:00+05:30" : null;
    const request = look?.request
      ? ({
          id: "help",
          status: "waiting",
          reason: "sound",
          created_at: "2026-12-23T10:32:00+05:30",
          messages: HELP_WORDS.slice(0, 1),
          overdue: false,
          waiting_until: until,
          ...look.request,
        } satisfies HelpRequest)
      : null;
    const nothing = async () => undefined;
    return {
      topics: [{ id: "gallery", jobTitle: "Backend Engineer" }],
      company: "Acme Talent",
      stage: request ? (request.status === "closed" ? "solved" : request.status) : "ask",
      answer: {
        help: request,
        company: "Acme Talent",
        support_email: "talent@acme.example",
        waiting_until: until,
      },
      unread: open ? null : (request?.messages.find((one) => one.sender === "team") ?? null),
      waitingUntil: until,
      open,
      setOpen,
      ask: nothing,
      write: nothing,
      close: nothing,
      carryOn: nothing,
      again: () => undefined,
      changes: 0,
    };
  }, [look, open]);
}

interface Look {
  voice: VoiceState;
  connection: Connection;
  remaining: number;
  lines: Line[];
  question?: Question | null;
  interim?: Line;
  phone?: "live" | "missing" | "none";
  services?: Partial<Record<"camera" | "face" | "microphone" | "screen", Health>>;
  notices?: StageNotice[];
  lost?: Lost;
  dialog?: boolean;
  /** No interviewer is in the room (ADR-0166). */
  away?: "interviewerComing" | "interviewerAway";
  /** Live help (ADR-0116): the request as it stands, and whether its window is open. */
  help?: { request: Partial<HelpRequest> | null; open: boolean; waits?: boolean };
}

const LOOKS: Record<string, Look> = {
  start: {
    voice: "speaking",
    connection: "connected",
    remaining: 1800,
    lines: [],
    question: null,
  },
  // Every interviewer is in another interview: nobody has come yet.
  "interviewer-coming": {
    voice: "paused",
    connection: "connected",
    remaining: 1800,
    lines: [],
    question: null,
    away: "interviewerComing",
  },
  "interviewer-away": {
    voice: "paused",
    connection: "connected",
    remaining: 1490,
    lines: CONVERSATION,
    away: "interviewerAway",
  },
  speaking: { voice: "speaking", connection: "connected", remaining: 1712, lines: CONVERSATION },
  listening: { voice: "listening", connection: "connected", remaining: 1650, lines: CONVERSATION },
  candidate: {
    voice: "listening",
    connection: "connected",
    remaining: 1598,
    lines: CONVERSATION,
    interim: {
      id: "6",
      speaker: "candidate",
      final: false,
      text: "I'd read that one from the primary, behind a",
    },
  },
  thinking: { voice: "thinking", connection: "connected", remaining: 1540, lines: CONVERSATION },
  reconnecting: {
    voice: "speaking",
    connection: "reconnecting",
    remaining: 1490,
    lines: CONVERSATION,
    services: { screen: "starting" },
  },
  coding: {
    voice: "waiting",
    connection: "connected",
    remaining: 1100,
    lines: CONVERSATION,
    question: CODE,
  },
  // A dropped connection while coding: it used to say nothing here.
  "coding-reconnecting": {
    voice: "waiting",
    connection: "reconnecting",
    remaining: 1100,
    lines: CONVERSATION,
    question: CODE,
  },
  // More words than its share of the window: the question scrolls, the code stays usable.
  "long-coding": {
    voice: "waiting",
    connection: "connected",
    remaining: 1100,
    lines: CONVERSATION,
    question: { ...CODE, text: `${CODE.text}\n\n${LONG_QUESTION.text}` },
  },
  "long-question": {
    voice: "listening",
    connection: "connected",
    remaining: 1020,
    lines: CONVERSATION,
    question: LONG_QUESTION,
  },
  // The owner's screen of 2026-11-25: three checks down, which widened the bar past the window.
  "services-down": {
    voice: "speaking",
    connection: "connected",
    remaining: 1300,
    lines: CONVERSATION,
    phone: "missing",
    services: { camera: "problem", microphone: "problem", screen: "problem" },
    notices: [
      {
        kind: "services",
        text: "Some of the checks that protect your interview didn't start. Please keep this window open; the app is trying again.",
      },
      {
        kind: "sound",
        text: "Your sound is off.",
        action: { label: "Turn on sound", run: () => undefined },
      },
    ],
  },
  "phone-missing": {
    voice: "speaking",
    connection: "connected",
    remaining: 1300,
    lines: CONVERSATION,
    phone: "missing",
    notices: [
      {
        kind: "phone",
        text: "Your phone's camera disconnected. Unlock the phone and keep its page open; it reconnects by itself.",
      },
    ],
  },
  "low-time": { voice: "speaking", connection: "connected", remaining: 95, lines: CONVERSATION },
  "five-minutes": { voice: "listening", connection: "connected", remaining: 284, lines: LONG },
  long: { voice: "speaking", connection: "connected", remaining: 1020, lines: LONG },
  // The voice couldn't connect: the app keeps trying, then leaves it to the candidate.
  "voice-lost": {
    voice: "listening",
    connection: "off",
    remaining: 1400,
    lines: [],
    lost: { error: "network", retrying: false, willRetry: true },
  },
  "voice-stopped": {
    voice: "waiting",
    connection: "off",
    remaining: 1100,
    lines: [],
    question: CODE,
    lost: { error: "unknown", retrying: false, willRetry: false },
  },
  // Live help: the window before a request, then each step of one.
  help: {
    voice: "listening",
    connection: "connected",
    remaining: 1200,
    lines: CONVERSATION,
    help: { request: null, open: true },
  },
  "help-waiting": {
    voice: "paused",
    connection: "connected",
    remaining: 1200,
    lines: CONVERSATION,
    help: { request: { status: "waiting" }, open: true, waits: true },
  },
  "help-overdue": {
    voice: "paused",
    connection: "connected",
    remaining: 1200,
    lines: CONVERSATION,
    help: { request: { status: "seen", overdue: true }, open: true, waits: true },
  },
  "help-answered": {
    voice: "paused",
    connection: "connected",
    remaining: 1200,
    lines: CONVERSATION,
    help: { request: { status: "answered", messages: HELP_WORDS }, open: true, waits: true },
  },
  "help-solved": {
    voice: "listening",
    connection: "connected",
    remaining: 1200,
    lines: CONVERSATION,
    help: { request: { status: "closed", messages: HELP_WORDS }, open: true },
  },
  "help-unread": {
    voice: "paused",
    connection: "connected",
    remaining: 1200,
    lines: CONVERSATION,
    question: CODE,
    help: { request: { status: "answered", messages: HELP_WORDS }, open: false, waits: true },
  },
  "end-dialog": {
    voice: "listening",
    connection: "connected",
    remaining: 1200,
    lines: CONVERSATION,
    dialog: true,
  },
};

/** A synthetic camera: a soft room and a figure, drawn into a canvas stream. */
function useFakeCamera(seed: number, on: boolean): VideoSource | null {
  const [source, setSource] = useState<VideoSource | null>(null);
  useEffect(() => {
    if (!on) return;
    const canvas = document.createElement("canvas");
    canvas.width = 640;
    canvas.height = 480;
    const context = canvas.getContext("2d");
    if (!context) return;
    const draw = () => {
      const wall = context.createLinearGradient(0, 0, 0, 480);
      wall.addColorStop(0, seed ? "#c9cfd8" : "#d8d2c8");
      wall.addColorStop(1, seed ? "#9aa3b0" : "#a99f92");
      context.fillStyle = wall;
      context.fillRect(0, 0, 640, 480);
      context.fillStyle = seed ? "#3b4250" : "#4a3f39";
      if (seed) {
        // The phone's view: the desk, the laptop and the candidate from the side.
        context.fillRect(120, 330, 400, 18);
        context.fillStyle = "#23272f";
        context.fillRect(300, 230, 170, 100);
        context.fillStyle = "#3b4250";
        context.beginPath();
        context.arc(200, 210, 46, 0, Math.PI * 2);
        context.fill();
        context.fillRect(150, 255, 100, 80);
      } else {
        context.beginPath();
        context.arc(320, 210, 78, 0, Math.PI * 2);
        context.fill();
        context.beginPath();
        context.ellipse(320, 470, 190, 150, 0, Math.PI, 0);
        context.fill();
      }
    };
    draw();
    const timer = window.setInterval(draw, 500);
    const [track] = canvas.captureStream(4).getVideoTracks();
    if (track) setSource(mediaSource(track));
    return () => {
      window.clearInterval(timer);
      track?.stop();
    };
  }, [seed, on]);
  return source;
}

const STARTER = "def merge_intervals(rows):\n    # rows: list of [start, end]\n    pass\n";

/** `?audio=1`: a synthetic voice (a tone that rises and falls like speech) drives the meters, to
 * measure the screen's cost while the interviewer speaks (perf, 2026-11-24). */
function useSyntheticVoice(on: boolean): MediaStreamTrack | null {
  const [track, setTrack] = useState<MediaStreamTrack | null>(null);
  useEffect(() => {
    if (!on) return;
    const context = new AudioContext();
    const tone = context.createOscillator();
    const swell = context.createOscillator();
    const depth = context.createGain();
    const gain = context.createGain();
    tone.frequency.value = 180;
    swell.frequency.value = 3;
    depth.gain.value = 0.4;
    gain.gain.value = 0.5;
    swell.connect(depth).connect(gain.gain);
    const out = context.createMediaStreamDestination();
    tone.connect(gain).connect(out);
    tone.start();
    swell.start();
    void context.resume().catch(() => undefined);
    setTrack(out.stream.getAudioTracks()[0] ?? null);
    return () => {
      setTrack(null);
      void context.close();
    };
  }, [on]);
  return track;
}

const DONE: Profile = {
  candidate: { id: "c-1", name: "Meera Iyer", email: "meera.iyer@example.test", locale: "en-US" },
  organization: { id: "o-1", name: "Acme Talent", support_email: "talent@acme.example" },
  interviews: [],
};

export function Gallery() {
  const params = new URLSearchParams(window.location.hash.split("?")[1] ?? "");
  const name = params.get("state") ?? "speaking";
  if (name === "prepare") return <PrepareGallery profile={DONE} />;
  if (name === "list") return <GalleryList />;
  if (name !== "completed") return <StageGallery name={name} params={params} />;
  return (
    <Shell profile={DONE} support={{ company: "Acme Talent", email: "talent@acme.example" }}>
      <CompletedScreen profile={DONE} jobTitle="Backend Engineer" />
    </Shell>
  );
}

/** `#/gallery?state=list`: every state, for a person and for the accessibility checks. */
function GalleryList() {
  return (
    <ul>
      {Object.keys(LOOKS).map((name) => (
        <li key={name}>
          <a href={`#/gallery?state=${name}`}>{name}</a>
        </li>
      ))}
    </ul>
  );
}

function StageGallery({ name, params }: { name: string; params: URLSearchParams }) {
  const voice = useSyntheticVoice(params.get("audio") === "1");
  const look = LOOKS[name] ?? LOOKS.speaking;
  const camera = useFakeCamera(0, look?.connection !== "connecting");
  const side = useFakeCamera(1, look?.phone === undefined || look.phone === "live");
  const [dialog, setDialog] = useState(look?.dialog ?? false);
  const help = useGalleryHelp(look?.help);
  const helpText = useTranslations("help.person");
  const interview = useTranslations("interview");
  standInForRust();
  if (!look) return null;
  const notices = [...(look.notices ?? [])];
  if (look.away) notices.push({ kind: "interviewer", text: interview(look.away) });
  if (help.waitingUntil) {
    notices.push({
      kind: "waiting",
      text: helpText("paused", { time: "10:42 AM" }),
      action: { label: helpText("continue"), run: () => undefined },
    });
  }
  if (help.unread) {
    notices.push({
      kind: "answer",
      text: helpText("answeredBy", { name: "Priya Nair", company: help.company }),
      action: { label: helpText("read"), run: () => help.setOpen(true) },
    });
  }
  const question = look.question === undefined ? LAG : look.question;
  const lines = look.interim ? [...look.lines, look.interim] : look.lines;
  const phoneHealth: Health = look.phone === "missing" ? "problem" : "ok";
  return (
    <LiveHelpContext.Provider value={help}>
      <div className="h-full bg-background text-foreground">
        <InterviewStage
          title={TITLE}
          company="Acme Talent"
          jobTitle="Backend Engineer"
          question={question}
          connection={look.connection}
          indicators={{
            camera: look.services?.camera ?? "ok",
            face: look.services?.face ?? "ok",
            microphone: look.services?.microphone ?? "ok",
            screen: look.services?.screen ?? "ok",
            phone: look.phone === "none" ? null : phoneHealth,
          }}
          remaining={look.remaining}
          voice={look.voice}
          lines={lines}
          console={
            question?.workspace === "code" ? (
              <CodingConsole
                interviewId="gallery"
                questionId={question.id}
                onSubmitted={() => undefined}
                onClosed={() => undefined}
                registerFlush={() => () => undefined}
                waits={help.waitingUntil !== null}
              />
            ) : null
          }
          camera={camera}
          phone={look.phone === "none" ? undefined : look.phone === "missing" ? null : side}
          phoneNote="Your phone isn't connected. Keep its page open."
          interviewerAudio={voice}
          microphone={null}
          notices={notices}
          support={{ company: "Acme Talent", email: "talent@acme.example" }}
          lost={look.lost ?? null}
          onRetry={() => undefined}
          onEnd={() => setDialog(true)}
          candidateSpeaking={name === "candidate"}
        />
        <EndDialog open={dialog} onOpenChange={setDialog} onEnd={() => setDialog(false)} />
      </div>
    </LiveHelpContext.Provider>
  );
}
