import type { CameraEvent } from "./types";

/** How long the candidate has, once the eye check stopped fitting, to look at the screen again. */
export const COME_BACK_MS = 120_000;
/** Looks away this close before the eye check stopped fitting are doubted with it. */
const SAME_MOVE_MS = 60_000;

/**
 * Takes back a look away that turns out to be a moved chair (C9, ADR-0112). Somebody who sits down
 * differently, or tilts the laptop's lid, looks "away" from where the eye check says their screen
 * is, and never comes back to it; somebody who looked away does. The eye check needs up to half a
 * minute to notice (`ScreenFit`), so a look away may have been reported by then. When the screen
 * isn't looked at again within two minutes, or the interview ends first, the same episode is sent
 * once more as `unmeasured`, and the server stops counting it.
 */
export class LookAwayCheck {
  private recent: { event: CameraEvent; at: number }[] = [];
  private lostAt: number | null = null;

  constructor(private readonly tell: (event: CameraEvent) => void) {}

  /** A look away was reported at `t` (monotonic ms); a later phase replaces the one before. */
  reported(event: CameraEvent, t: number): void {
    this.recent = this.recent.filter((known) => known.event.started_at !== event.started_at);
    this.recent.push({ event, at: t });
  }

  /** Each frame: whether the eye check fits how the candidate sits now. */
  look(t: number, fits: boolean): void {
    if (fits) {
      this.lostAt = null;
      this.recent = this.recent.filter((known) => t - known.at < SAME_MOVE_MS);
      return;
    }
    this.lostAt ??= t;
    if (t - this.lostAt >= COME_BACK_MS) this.takeBack();
  }

  /** The module stops: a candidate who hasn't come back by now isn't said to have looked away. */
  stop(): void {
    if (this.lostAt !== null) this.takeBack();
    this.recent = [];
  }

  private takeBack(): void {
    for (const { event } of this.recent) {
      this.tell({
        ...event,
        details: { ...event.details, phase: "ended", unmeasured: true },
      });
    }
    this.recent = [];
  }
}
