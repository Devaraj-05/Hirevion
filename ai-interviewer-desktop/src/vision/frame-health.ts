/**
 * When the face module counts as failed, and when it has come back (C8-15). The owner's run of
 * 2026-12-02 showed "Needs attention" and "the checks didn't start" for most of an interview
 * because one frame took longer than 2 s; face tracking kept working. A slow frame or a failed
 * grab is a hiccup: the module has failed only after this many in a row, or after this long with
 * no frame analysed at all.
 */
export const FAILURES_IN_A_ROW = 5;
export const SILENT_MS = 15_000;

export class FrameHealth {
  private failures = 0;
  private lastGood: number;
  private failing = false;

  constructor(now: number) {
    this.lastGood = now;
  }

  /** A frame failed (unanswered, not grabbed, the worker's error). True when the module has
   * just become failed. */
  failed(now: number): boolean {
    this.failures += 1;
    return this.check(now);
  }

  /** True when the module has just become failed: too many failures, or too long a silence. */
  check(now: number): boolean {
    if (this.failing) return false;
    if (this.failures >= FAILURES_IN_A_ROW || now - this.lastGood >= SILENT_MS) {
      this.failing = true;
      return true;
    }
    return false;
  }

  /** A frame was analysed. True when the module had failed and has just come back. */
  ok(now: number): boolean {
    this.failures = 0;
    this.lastGood = now;
    const recovered = this.failing;
    this.failing = false;
    return recovered;
  }
}
