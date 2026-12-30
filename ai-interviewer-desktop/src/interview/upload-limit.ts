/**
 * How fast the recordings may upload while the interview runs (Q136, ADR-0110). The recording and
 * the voice share one connection: an upload that fills it makes the interviewer's words arrive
 * late or not at all, and the recording can always finish afterwards.
 *
 * The limit starts at 60% of the measured upload speed less what the live voice and video need.
 * When the voice suffers it is halved at once, and the live video steps down with it; it comes
 * back a little at a time once the connection has been healthy for a while. It never reaches
 * zero: a recording that stops for good would fill the disk.
 */

export type VideoLevel = "full" | "low" | "least";

/** What the screen saw of the connection in the last couple of seconds; null when unknown. */
export interface LinkSample {
  atMs: number;
  /** Lost voice packets, either way, the worse of the two. */
  lossPercent: number | null;
  rttMs: number | null;
  /** What WebRTC believes it could send now. */
  availableKbps: number | null;
  /** LiveKit calls the connection poor or lost, or the interviewer's voice stopped arriving. */
  suffering: boolean;
  reconnecting: boolean;
}

export interface UploadPlan {
  uploadKbps: number;
  video: VideoLevel;
}

/** The share of the measured speed that the call and the recordings use together: a home
 * connection is rarely the interview's alone, and a full one queues everybody's packets. */
const SHARE = 0.6;
/** The voice with its error correction, and the live video's two layers (`LIVE_VIDEO`). */
export const VOICE_KBPS = 130;
export const LIVE_VIDEO_KBPS = 660;
/** What an unmeasured connection is taken to be: the least the interview asks for. */
export const ASSUMED_MBPS = 5;

const FLOOR_KBPS = { least: 64, most: 250, share: 0.05 } as const;
const BAD = { lossPercent: 5, rttMs: 400, rttGrowth: 3 } as const;
const HEALTHY = { lossPercent: 2, rttMs: 300, rttGrowth: 2 } as const;
/** Healthy this long before the uploads speed up again, then a step this often. */
const CALM_MS = 10_000;
const STEP_MS = 5_000;
const STEP_SHARE = 0.05;
/** At the full limit and healthy this long before the live video gains a level. */
const VIDEO_CALM_MS = 20_000;
/** WebRTC's estimate of what it could send follows what it does send. While the live video is held
 * at its least, and for this long after it was let go again, a low one is our own doing. */
const ESTIMATE_GROWS_MS = 10_000;

const LESS: Record<VideoLevel, VideoLevel> = { full: "low", low: "least", least: "least" };
const MORE: Record<VideoLevel, VideoLevel> = { least: "low", low: "full", full: "full" };

export class UploadLimiter {
  /** The most the recordings get while everything is well. */
  readonly ceilingKbps: number;
  /** The least they get however bad it is. */
  readonly floorKbps: number;
  private uploadKbps: number;
  private video: VideoLevel = "full";
  private lowestRtt: number | null = null;
  private healthySince: number | null = null;
  private lastStep = 0;
  private lastVideoStep = 0;
  /** When the live video last left its least; from the start it never was there. */
  private videoFreeSince = Number.NEGATIVE_INFINITY;

  /** `measuredMbps`: the system check's upload speed, or null when it is unknown. */
  constructor(measuredMbps: number | null) {
    const kbps = (measuredMbps ?? ASSUMED_MBPS) * 1_000;
    this.floorKbps = Math.round(
      Math.min(FLOOR_KBPS.most, Math.max(FLOOR_KBPS.least, kbps * FLOOR_KBPS.share)),
    );
    this.ceilingKbps = Math.max(
      this.floorKbps,
      Math.round(kbps * SHARE - VOICE_KBPS - LIVE_VIDEO_KBPS),
    );
    this.uploadKbps = this.ceilingKbps;
  }

  get plan(): UploadPlan {
    return { uploadKbps: this.uploadKbps, video: this.video };
  }

  /** Takes one look at the connection and returns what holds from now on. */
  update(sample: LinkSample): UploadPlan {
    const { atMs, rttMs } = sample;
    if (rttMs !== null) this.lowestRtt = Math.min(rttMs, this.lowestRtt ?? rttMs);
    if (sample.reconnecting) {
      // The connection is being made again: everything it can carry belongs to that.
      this.uploadKbps = this.floorKbps;
      this.video = "least";
      this.healthySince = null;
      return this.plan;
    }
    if (this.isBad(sample)) {
      this.uploadKbps = Math.max(this.floorKbps, Math.round(this.uploadKbps / 2));
      this.video = LESS[this.video];
      this.healthySince = null;
      return this.plan;
    }
    if (!this.isHealthy(sample)) {
      // Neither well nor suffering: hold, and start counting again.
      this.healthySince = null;
      return this.plan;
    }
    if (this.healthySince === null) {
      this.healthySince = atMs;
      this.lastStep = atMs;
      this.lastVideoStep = atMs;
    }
    if (this.uploadKbps < this.ceilingKbps) {
      this.lastVideoStep = atMs;
      if (atMs - this.healthySince >= CALM_MS && atMs - this.lastStep >= STEP_MS) {
        const step = Math.max(32, Math.round(this.ceilingKbps * STEP_SHARE));
        this.uploadKbps = Math.min(this.ceilingKbps, this.uploadKbps + step);
        this.lastStep = atMs;
      }
    } else if (this.video !== "full" && atMs - this.lastVideoStep >= VIDEO_CALM_MS) {
      // The live picture comes back last: a person may be watching it, but nobody depends on it.
      if (this.video === "least") this.videoFreeSince = atMs;
      this.video = MORE[this.video];
      this.lastVideoStep = atMs;
    }
    return this.plan;
  }

  private isBad({ atMs, lossPercent, rttMs, availableKbps, suffering }: LinkSample): boolean {
    const believed = this.video !== "least" && atMs - this.videoFreeSince >= ESTIMATE_GROWS_MS;
    return (
      suffering ||
      (lossPercent !== null && lossPercent >= BAD.lossPercent) ||
      (rttMs !== null && rttMs >= Math.max(BAD.rttMs, this.usual(BAD.rttGrowth))) ||
      (believed && availableKbps !== null && availableKbps < VOICE_KBPS * 2)
    );
  }

  private isHealthy({ lossPercent, rttMs }: LinkSample): boolean {
    return (
      (lossPercent === null || lossPercent < HEALTHY.lossPercent) &&
      (rttMs === null || rttMs < Math.max(HEALTHY.rttMs, this.usual(HEALTHY.rttGrowth)))
    );
  }

  /** The line's own round trip, times `growth`: 350 ms is normal for a satellite link, and a
   * queue of our own making for a line that answers in 30. */
  private usual(growth: number): number {
    return (this.lowestRtt ?? 0) * growth;
  }
}
