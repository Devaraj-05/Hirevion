import type { AppsToClose } from "../native/commands";

/**
 * What the apps check before Start asks of the candidate. Owner, 2026-11-21: "ask the candidate
 * to close all the background and other applications" (ADR-0046); 2026-12-02: "if he wants to
 * start with background apps dont start the interview at all" (C8-17, ADR-0074). Every app the
 * look finds, blocked, running in the background or simply open, must be closed before Start;
 * the native start command looks again and refuses otherwise. `null`: the interview doesn't
 * check apps. `"failed"`: the look didn't work, so the candidate is asked to close apps
 * themselves and may go on (the monitor still reports during the interview).
 */
export type AppsVerdict = "close" | "advise" | "clear";

export function appsVerdict(apps: AppsToClose | "failed" | null): AppsVerdict {
  if (apps === null) return "clear";
  if (apps === "failed") return "advise";
  const found = apps.blocked.length + apps.background.length + apps.open.length;
  return found > 0 ? "close" : "clear";
}

/** The test build's way past apps that hold Start back (debug-only `HV_DESKTOP_ALLOW_OPEN_APPS`;
 * a release build never offers it, and its start command refuses anyway). */
export function continueAnyway(verdict: AppsVerdict, allowOpenApps: boolean): boolean {
  return verdict === "close" && allowOpenApps;
}
