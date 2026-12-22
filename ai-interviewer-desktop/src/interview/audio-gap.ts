/**
 * Notices when the interviewer's voice didn't reach the candidate (Q21, ADR-0110): the sound
 * stopped arriving while the interviewer was speaking, or the connection was made again. Each gap
 * is told to the interviewer once, when it ends, so it can say again what was missed.
 *
 * A rejoin (a new place in the room) isn't reported here: the interviewer greets that by itself.
 */

/** Shorter silences are ordinary hiccups that WebRTC fills in. */
export const GAP_MIN_MS = 1_500;
/** A reconnect shorter than this lost at most a syllable. */
const RECONNECT_MIN_MS = 500;

export class AudioGapWatch {
  private packets: number | null = null;
  /** When sound last arrived during this turn of the interviewer; null until some has. */
  private lastSoundMs: number | null = null;
  private reconnectingSince: number | null = null;

  /** Whether the voice is missing right now, for the upload limit. */
  stalled(atMs: number): boolean {
    return (
      this.reconnectingSince !== null ||
      (this.lastSoundMs !== null && atMs - this.lastSoundMs >= GAP_MIN_MS)
    );
  }

  /**
   * One look at the interviewer's audio: how many packets have arrived so far (null without a
   * track) and whether the interviewer is speaking. Returns the seconds of a gap that just ended.
   */
  look(atMs: number, packets: number | null, speaking: boolean): number | null {
    const arrived = packets !== null && this.packets !== null && packets > this.packets;
    // A new track counts from the start again.
    this.packets = packets;
    if (this.reconnectingSince !== null) return null;
    const missing = this.lastSoundMs === null ? 0 : atMs - this.lastSoundMs;
    if (arrived) {
      this.lastSoundMs = speaking ? atMs : null;
      return seconds(missing, GAP_MIN_MS);
    }
    if (!speaking) {
      // The turn ended while nothing was arriving: its last words were missed.
      this.lastSoundMs = null;
      return seconds(missing, GAP_MIN_MS);
    }
    return null;
  }

  reconnecting(atMs: number): void {
    this.reconnectingSince ??= Math.min(atMs, this.lastSoundMs ?? atMs);
  }

  /** The connection is back in the same room. Returns the seconds it was gone. */
  reconnected(atMs: number): number | null {
    const since = this.reconnectingSince;
    this.reconnectingSince = null;
    this.lastSoundMs = null;
    return since === null ? null : seconds(atMs - since, RECONNECT_MIN_MS);
  }
}

function seconds(ms: number, least: number): number | null {
  return ms >= least ? Math.round(ms / 100) / 10 : null;
}
