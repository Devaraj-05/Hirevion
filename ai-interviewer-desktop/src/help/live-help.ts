import type { HelpMessage, HelpRequest, InterviewSummary } from "../native/commands";

/**
 * Live help (ADR-0116): the candidate asks a person of the hiring team, who is told at once, and
 * reads the answer in the app. A running interview waits meanwhile, with its clock stopped.
 */

/** How often an open request is read. Only an open one is: nobody can write first. */
export const HELP_POLL_MS = 4_000;
/** The longest message the server takes. */
export const HELP_TEXT_MAX = 1000;

/** Where a request stands, as the help window shows it. */
export type HelpStage = "ask" | "waiting" | "seen" | "answered" | "solved";

/** `waited`: the request was open while this window of the app was, and the team closed it. */
export function stageOf(help: HelpRequest | null, waited: boolean): HelpStage {
  if (!help) return "ask";
  if (help.status !== "closed") return help.status;
  return waited ? "solved" : "ask";
}

export function stillOpen(help: HelpRequest | null): boolean {
  return help !== null && help.status !== "closed";
}

/** The team's newest message, unless it is the one the candidate already read. */
export function newestUnread(help: HelpRequest | null, read: string | null): HelpMessage | null {
  const newest = help?.messages.filter((message) => message.sender === "team").at(-1);
  return newest && newest.id !== read ? newest : null;
}

/** The interviews a person can be asked about: the server takes a request only while an
 * interview's window is open (before that, the invitation says who to write to). */
export function askable(interviews: readonly InterviewSummary[], nowMs: number) {
  return interviews.filter(
    (interview) =>
      interview.attempt === "reconnect" ||
      (interview.attempt === "available" &&
        Date.parse(interview.starts_at) <= nowMs &&
        nowMs < Date.parse(interview.expires_at)),
  );
}

const KEY = "hv:help:";

/** Which interviews have an open request, so that the answer is found after the app was closed.
 * Only that there is one: what was written stays on the server. */
export function helpStore(storage: Storage | null) {
  return {
    has: (interviewId: string): boolean => {
      try {
        return storage?.getItem(KEY + interviewId) === "open";
      } catch {
        return false;
      }
    },
    set: (interviewId: string, open: boolean) => {
      try {
        if (open) storage?.setItem(KEY + interviewId, "open");
        else storage?.removeItem(KEY + interviewId);
      } catch {
        // Without storage the candidate asks again after a restart.
      }
    },
  };
}
