import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { commands, type HelpAnswer, type HelpMessage, type HelpReason } from "../native/commands";
import {
  HELP_POLL_MS,
  type HelpStage,
  helpStore,
  newestUnread,
  stageOf,
  stillOpen,
} from "./live-help";

/** An interview a person can be asked about. */
export interface HelpTopic {
  id: string;
  jobTitle: string;
}

export interface LiveHelp {
  /** What a person can be asked about; empty before sign-in and after the interview. */
  topics: readonly HelpTopic[];
  /** The hiring company, by the name the candidate knows. */
  company: string;
  stage: HelpStage;
  answer: HelpAnswer | null;
  /** What the team wrote that the candidate hasn't seen, while the window is closed. */
  unread: HelpMessage | null;
  /** The interview waits, its clock stopped, until then at most. */
  waitingUntil: string | null;
  open: boolean;
  setOpen: (open: boolean) => void;
  ask: (interviewId: string, reason: HelpReason, note: string) => Promise<void>;
  write: (text: string) => Promise<void>;
  /** No more help is needed. A waiting interview goes on. */
  close: () => Promise<void>;
  /** The candidate is ready to go on; the conversation stays open. */
  carryOn: () => Promise<void>;
  /** Forgets a solved request, so that another can be asked. */
  again: () => void;
  /** Counts what the candidate did here, so that the interview screen can tell the interviewer. */
  changes: number;
}

export const LiveHelpContext = createContext<LiveHelp | null>(null);
export const useLiveHelp = () => useContext(LiveHelpContext);

const store = helpStore(
  (() => {
    try {
      return globalThis.localStorage ?? null;
    } catch {
      return null;
    }
  })(),
);
/** Reading less often while the server can't be reached. */
const SLOWEST_POLL_MS = 30_000;

/**
 * The one place that knows about the candidate's request (ADR-0116): every screen's Help window
 * shows it, and it goes on being read while they move between screens or into the interview.
 */
export function LiveHelpProvider({
  topics,
  company,
  children,
}: {
  topics: readonly HelpTopic[];
  company: string;
  children: ReactNode;
}) {
  const [about, setAbout] = useState<string | null>(null);
  const [answer, setAnswer] = useState<HelpAnswer | null>(null);
  // The team closed the request while the candidate was waiting for them.
  const [waited, setWaited] = useState(false);
  const [read, setRead] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [changes, setChanges] = useState(0);
  const wasOpen = useRef(false);

  const adopt = useCallback((interviewId: string, next: HelpAnswer, closedHere = false) => {
    const opened = stillOpen(next.help);
    if (opened) setWaited(false);
    else if (wasOpen.current) setWaited(!closedHere);
    wasOpen.current = opened;
    store.set(interviewId, opened);
    setAbout(interviewId);
    setAnswer(next);
  }, []);

  // A request from before the app was closed, or from the screen before this one.
  const ids = topics.map((topic) => topic.id).join(" ");
  useEffect(() => {
    let live = true;
    const asked = ids.split(" ").find((id) => id && store.has(id));
    if (asked) {
      void commands
        .help(asked)
        .then((next) => {
          if (live) adopt(asked, next);
        })
        .catch(() => undefined);
    }
    return () => {
      live = false;
    };
  }, [ids, adopt]);

  const waiting = stillOpen(answer?.help ?? null);
  useEffect(() => {
    if (!about || !waiting) return;
    let live = true;
    let timer: number | undefined;
    let pause = HELP_POLL_MS;
    const look = async () => {
      try {
        const next = await commands.help(about);
        if (!live) return;
        pause = HELP_POLL_MS;
        adopt(about, next);
      } catch {
        // The last answer stays on the screen, and the next read puts it right.
        pause = Math.min(pause * 2, SLOWEST_POLL_MS);
      }
      if (live) timer = window.setTimeout(() => void look(), pause);
    };
    timer = window.setTimeout(() => void look(), pause);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [about, waiting, adopt]);

  const newest = newestUnread(answer?.help ?? null, null)?.id ?? null;
  useEffect(() => {
    if (open && newest) setRead(newest);
  }, [open, newest]);

  const value = useMemo<LiveHelp>(() => {
    /** Runs one of the candidate's own calls and shows what the server says after it. */
    const act = async (
      interviewId: string | null,
      call: (interviewId: string) => Promise<HelpAnswer>,
      closedHere = false,
    ) => {
      if (!interviewId) return;
      adopt(interviewId, await call(interviewId), closedHere);
      setChanges((count) => count + 1);
    };
    return {
      topics,
      company,
      stage: stageOf(answer?.help ?? null, waited),
      answer,
      unread: open ? null : newestUnread(answer?.help ?? null, read),
      waitingUntil: answer?.waiting_until ?? null,
      open,
      setOpen,
      ask: (interviewId, reason, note) =>
        act(interviewId, (id) => commands.askForHelp(id, reason, note)),
      write: (text) => act(about, (id) => commands.writeForHelp(id, text)),
      close: () => act(about, commands.closeHelp, true),
      carryOn: () => act(about, commands.continueInterview),
      again: () => setWaited(false),
      changes,
    };
  }, [topics, company, answer, waited, read, open, about, changes, adopt]);

  return <LiveHelpContext.Provider value={value}>{children}</LiveHelpContext.Provider>;
}
