import type { EventDraft } from "./event-queue";

/**
 * Whether the candidate is on the interview's page: the browser's half of what the desktop's
 * monitor sees. A page knows that it lost the focus or was hidden, and never what came instead.
 *
 * The rules are the desktop's (`event-queue/src/rules.rs`): a short look elsewhere isn't
 * reported, and a long one is reported in back-to-back chunks while it lasts.
 */

export type Presence = "here" | "away" | "hidden";

const EVENT = { away: "APPLICATION_FOCUS_CHANGE", hidden: "WINDOW_MINIMIZED" } as const;
const DEFAULT_AFTER_MS = 3_000;
const SPLIT_AFTER_MS = 10_000;
/** How the interview is named in the event, where the desktop names its program. */
const PAGE = "Interview page";

interface Period {
  kind: "away" | "hidden";
  since: number;
  chunkStart: number;
}

export class FocusWatch {
  private period: Period | null = null;

  constructor(
    private readonly thresholds: Record<string, { warn_after_ms?: number | null }> = {},
  ) {}

  /** What to report when the page's presence changed at `nowMs` (server time). */
  changed(presence: Presence, nowMs: number): EventDraft[] {
    if (presence === (this.period?.kind ?? "here")) return [];
    const drafts = this.close(nowMs);
    this.period = presence === "here" ? null : { kind: presence, since: nowMs, chunkStart: nowMs };
    return drafts;
  }

  /** Called about once a second. */
  tick(nowMs: number): EventDraft[] {
    const period = this.period;
    if (!period || nowMs - period.chunkStart < SPLIT_AFTER_MS) return [];
    const draft = this.draft(period, nowMs, true);
    period.chunkStart = nowMs;
    return [draft];
  }

  /** The interview is over. */
  finish(nowMs: number): EventDraft[] {
    const drafts = this.close(nowMs);
    this.period = null;
    return drafts;
  }

  private close(nowMs: number): EventDraft[] {
    const period = this.period;
    if (!period) return [];
    const after = this.thresholds[EVENT[period.kind]]?.warn_after_ms ?? DEFAULT_AFTER_MS;
    const continued = period.chunkStart !== period.since;
    if (!continued && nowMs - period.since < after) return [];
    return [this.draft(period, nowMs, false)];
  }

  private draft(period: Period, nowMs: number, ongoing: boolean): EventDraft {
    const details = {
      ongoing,
      continued: period.chunkStart !== period.since,
      seen_by: "browser",
    };
    return {
      event: EVENT[period.kind],
      source: "native",
      started_at: new Date(period.chunkStart).toISOString(),
      duration_ms: Math.max(0, Math.round(nowMs - period.chunkStart)),
      confidence: 1,
      details:
        period.kind === "away"
          ? { previous_app: PAGE, new_app: null, apps: [], ...details }
          : { app: PAGE, ...details },
    };
  }
}
