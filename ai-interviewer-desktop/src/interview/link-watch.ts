import type { TrackPublishDefaults } from "livekit-client";
import { VideoPresets } from "livekit-client";
import { AudioGapWatch } from "./audio-gap";
import { type LinkSample, UploadLimiter, type UploadPlan, type VideoLevel } from "./upload-limit";

/**
 * Watches the interview's connection (ADR-0110) and acts on it: the recordings' upload limit and
 * the live video give way to the voice, and a gap in the interviewer's voice is told to the
 * interviewer. It reads WebRTC's own statistics; nothing is measured by sending more.
 */

type Stat = Record<string, unknown>;
export interface Report {
  values(): Iterable<unknown>;
}

/** The interviewer's sound is looked at often enough to time a gap to half a second. */
const LOOK_MS = 500;
/** Every fourth look also reads the way up and moves the limit. */
const LIMIT_EVERY = 4;

/**
 * What the app publishes in the room. The voice goes first in every queue the browser has, and the
 * live picture last. The picture is for a person looking in; the recording is the evidence, so
 * half a megabit is enough here (LiveKit's own default is 1.7).
 */
export const LIVE_PUBLISH: TrackPublishDefaults = {
  audioPreset: { maxBitrate: 48_000, priority: "high" },
  videoEncoding: { maxBitrate: 500_000, maxFramerate: 15, priority: "low" },
  videoSimulcastLayers: [VideoPresets.h180],
};

const VIDEO_SHARE: Record<VideoLevel, number> = { full: 1, low: 0.4, least: 0.15 };

export interface LinkDeps {
  /** The published microphone's statistics (the way up). */
  microphone(): Promise<Report | undefined>;
  /** The interviewer's voice as it arrives (the way down). */
  interviewer(): Promise<Report | undefined>;
  speaking(): boolean;
  /** LiveKit calls this connection poor or lost. */
  poor(): boolean;
  /** A new limit and video level; called at the start and whenever they change. */
  apply(plan: UploadPlan): void;
  /** The interviewer's voice was missing for this long; called once per gap. */
  onGap(seconds: number): void;
  now(): number;
  repeat(run: () => void, ms: number): () => void;
}

export class LinkWatch {
  private readonly limiter: UploadLimiter;
  private readonly gaps = new AudioGapWatch();
  private applied: UploadPlan | null = null;
  private cancel: (() => void) | null = null;
  private looks = 0;
  private busy = false;
  private reconnectingNow = false;
  private voiceBefore: { received: number; lost: number } | null = null;
  private voiceLost: number | null = null;

  constructor(
    measuredMbps: number | null,
    private readonly deps: LinkDeps,
  ) {
    this.limiter = new UploadLimiter(measuredMbps);
  }

  start(): void {
    if (this.cancel) return;
    this.apply(this.limiter.plan);
    this.cancel = this.deps.repeat(() => void this.look(), LOOK_MS);
  }

  stop(): void {
    this.cancel?.();
    this.cancel = null;
  }

  reconnecting(): void {
    this.reconnectingNow = true;
    this.gaps.reconnecting(this.deps.now());
    this.apply(this.limiter.update(this.sample(undefined)));
  }

  reconnected(): void {
    this.reconnectingNow = false;
    this.voiceBefore = null;
    this.tell(this.gaps.reconnected(this.deps.now()));
  }

  /** One look; the timer calls it. A slow one is never overtaken by the next. */
  async look(): Promise<void> {
    if (this.busy) return;
    this.busy = true;
    try {
      const voice = counted(await this.deps.interviewer().catch(() => undefined));
      this.tell(this.gaps.look(this.deps.now(), voice?.received ?? null, this.deps.speaking()));
      this.looks += 1;
      if (this.looks % LIMIT_EVERY !== 0) return;
      this.voiceLost = lossBetween(this.voiceBefore, voice);
      this.voiceBefore = voice;
      const microphone = await this.deps.microphone().catch(() => undefined);
      this.apply(this.limiter.update(this.sample(microphone)));
    } finally {
      this.busy = false;
    }
  }

  private sample(microphone: Report | undefined): LinkSample {
    const now = this.deps.now();
    const up = answered(microphone);
    const losses = [up.lossPercent, this.voiceLost].filter((loss) => loss !== null);
    return {
      atMs: now,
      lossPercent: losses.length > 0 ? Math.max(...losses) : null,
      rttMs: up.rttMs,
      availableKbps: up.availableKbps,
      suffering: this.deps.poor() || this.gaps.stalled(now),
      reconnecting: this.reconnectingNow,
    };
  }

  private apply(plan: UploadPlan): void {
    if (plan.uploadKbps === this.applied?.uploadKbps && plan.video === this.applied.video) return;
    this.applied = plan;
    this.deps.apply(plan);
  }

  private tell(gap: number | null): void {
    if (gap !== null) this.deps.onGap(gap);
  }
}

const number = (value: unknown): number | null =>
  typeof value === "number" && Number.isFinite(value) ? value : null;

function stats(report: Report | undefined): Stat[] {
  return [...(report?.values() ?? [])].filter(
    (value): value is Stat => typeof value === "object" && value !== null,
  );
}

function counted(report: Report | undefined): { received: number; lost: number } | null {
  const inbound = stats(report).find((stat) => stat.type === "inbound-rtp");
  const received = number(inbound?.packetsReceived);
  return received === null ? null : { received, lost: number(inbound?.packetsLost) ?? 0 };
}

/** The voice packets lost since the last look, as a percentage; null when none were due. */
function lossBetween(
  before: { received: number; lost: number } | null,
  now: { received: number; lost: number } | null,
): number | null {
  if (!before || !now) return null;
  const received = now.received - before.received;
  const lost = Math.max(0, now.lost - before.lost);
  // A new track counts from zero again; a silent interviewer sends too little to judge by.
  if (received < 0 || received + lost < 10) return null;
  return (100 * lost) / (received + lost);
}

/** What the server says it received of the microphone, and what WebRTC could send now. */
function answered(report: Report | undefined): {
  lossPercent: number | null;
  rttMs: number | null;
  availableKbps: number | null;
} {
  const all = stats(report);
  const remote = all.find((stat) => stat.type === "remote-inbound-rtp");
  const pair = all.find(
    (stat) => stat.type === "candidate-pair" && number(stat.availableOutgoingBitrate) !== null,
  );
  const loss = number(remote?.fractionLost);
  // The browser's own first: the other is partly the media server's clock, which can be off.
  const rtt = number(pair?.currentRoundTripTime) ?? number(remote?.roundTripTime);
  const available = number(pair?.availableOutgoingBitrate);
  return {
    lossPercent: loss === null ? null : loss * 100,
    rttMs: rtt === null ? null : rtt * 1_000,
    availableKbps: available === null ? null : available / 1_000,
  };
}

/** Scales the live video's layers to `level`, from the bitrates it was published with. */
export class VideoThrottle {
  private full: (number | undefined)[] | null = null;

  async set(
    sender: Pick<RTCRtpSender, "getParameters" | "setParameters"> | undefined,
    level: VideoLevel,
  ): Promise<void> {
    if (!sender) return;
    const parameters = sender.getParameters();
    if (!parameters.encodings?.length) return;
    this.full ??= parameters.encodings.map((encoding) => encoding.maxBitrate);
    parameters.encodings.forEach((encoding, index) => {
      const full = this.full?.[index];
      if (full !== undefined) encoding.maxBitrate = Math.round(full * VIDEO_SHARE[level]);
    });
    await sender.setParameters(parameters);
  }
}
