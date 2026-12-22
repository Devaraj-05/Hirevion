import type { AppsToClose, OpenApps } from "../native/commands";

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

/** A test server's way past apps that hold Start back: the briefing's `open_apps` is
 * `"allow"` (C8-29, ADR-0088). A production server always says `"close"`, and the native start
 * command follows the same briefing. */
export function continueAnyway(verdict: AppsVerdict, openApps: OpenApps): boolean {
  return verdict === "close" && openApps === "allow";
}

/** One app as the candidate knows it. */
export interface NamedApp {
  name: string;
  /** Its window's title, when it says more than the name. */
  title: string | null;
}

/** The program's file name without its `.exe`. */
export function appName(file: string): string {
  return file.replace(/\.exe$/i, "");
}

const byName = (a: NamedApp, b: NamedApp) => a.name.localeCompare(b.name);

/**
 * The running apps that hold Start back, by name (owner, 2026-12-18; ADR-0104): those with an
 * open window in one list, whether the policy blocks them or not, so the list never says what is
 * on the blocklist; and the blocked ones running without a window.
 */
export function holdingStart(apps: AppsToClose | "failed" | null): {
  windows: NamedApp[];
  background: NamedApp[];
} {
  if (apps === null || apps === "failed") return { windows: [], background: [] };
  const named = (found: AppsToClose["open"]) =>
    found
      .map(({ name, window_title }) => {
        const shown = appName(name);
        const title = window_title?.trim() || null;
        return { name: shown, title: title === shown ? null : title };
      })
      .sort(byName);
  return { windows: named([...apps.blocked, ...apps.open]), background: named(apps.background) };
}
