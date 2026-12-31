import type { AppInfo } from "../native/commands";

/**
 * A technical problem, reported with the app's own log (ADR-0174). What is sent is exactly what
 * was shown: the page sends the text it displayed, after the candidate read it and agreed.
 */

/** The words the candidate agrees to (`help.problem.agree`). A change to what they say needs a new
 * number here and in the server (`hirevion_core.support.reports.WORDS_VERSION`). */
export const WORDS_VERSION = "1";
/** The most the server takes. */
export const LOG_MAX = 200_000;

export interface ProblemReport {
  agreed_to: string;
  client: "app" | "browser";
  app_version: string;
  os: string;
  note: string;
  log: string;
}

export interface ProblemSent {
  /** What the candidate can quote on the phone or in an email. */
  reference: string;
  kept_until: string;
}

/** The log as it is shown and sent: its end, when it is longer than the server takes. */
export function shownLog(log: string): string {
  if (log.length <= LOG_MAX) return log;
  const end = log.slice(-LOG_MAX);
  // Not from the middle of a line.
  return end.slice(end.indexOf("\n") + 1);
}

export function problemReport(info: AppInfo, note: string, shown: string): ProblemReport {
  return {
    agreed_to: WORDS_VERSION,
    client: info.channel === "browser" ? "browser" : "app",
    app_version: info.version.slice(0, 40),
    os: info.os.slice(0, 200),
    note: note.trim(),
    log: shown,
  };
}

/** There is something to send, and the candidate agreed to send it. */
export function canSend(agreed: boolean, note: string, shown: string): boolean {
  return agreed && (note.trim() !== "" || shown.trim() !== "");
}
