import {
  AFTER_CLICK_MS,
  type Calibration,
  calibratedDirection,
  judge,
  onScreen,
  type PointReading,
  quality,
  ReadingWindow,
} from "../calibration";
import { DEFAULT_VISION_CONFIG, firstThreshold } from "../config";
import { SignalEngine } from "../engine";
import {
  type Blendshape,
  type GazeDirection,
  type GazeReading,
  type Point,
  readingFromLandmarks,
} from "../gaze";
import { clearReading, GazeJudge } from "../gaze-judge";
import { LookAwayCheck } from "../look-aways";
import type { CameraEvent, FrameStats } from "../types";
import { type Span, scoreIntervals } from "./evaluate";

/**
 * How well the eye check and the gaze rules work, measured (C9, PRD §57, ADR-0112): frames with a
 * known gaze go through the product's own code (`readingFromLandmarks` → `ReadingWindow` →
 * `judge` → `GazeJudge` → the signal engine → `LookAwayCheck`), whether generated (`gaze-people.ts`) or recorded
 * from a consenting volunteer (`gaze-recordings.ts`). It answers three questions: how far off a
 * reading is (degrees, and the wrong side of the screen's edge), how often somebody who looked at
 * the screen is reported as looking away, and how often the answer is "not measured".
 */

/** The screen in front of the candidate, in cm; the camera is centred above it. */
export interface Screen {
  widthCm: number;
  heightCm: number;
  distanceCm: number;
  /** From the camera down to the picture's top edge. */
  cameraAboveCm: number;
}

/** A place in the plane of the screen: from its left edge (0, as the candidate sees it) to its
 * right (1), and from the top (0) to the bottom (1). Off the screen is below 0 or above 1. */
export interface Spot {
  x: number;
  y: number;
}

/** One camera frame's landmarks, blendshapes and brightness, as MediaPipe gives them. */
export interface GazeFrame {
  t: number;
  landmarks: readonly Point[];
  shapes: readonly Blendshape[];
  luma: number;
}

/** Where the candidate really looked from `start` to `end`. */
export interface TrueLook {
  start: number;
  end: number;
  at: Spot;
}

/** One person: their eye check (null when they skipped it) and their interview. */
export interface GazeCase {
  id: string;
  /** What the case is an example of: "typical", "glasses", "moved chair". */
  profile: string;
  screen: Screen;
  /** The five clicks in the check's order (top-left, top-right, bottom-right, bottom-left,
   * centre), with the frames around them. */
  check: { frames: Iterable<GazeFrame>; clicks: readonly number[] } | null;
  frames: Iterable<GazeFrame>;
  /** In time order; a moment without one isn't scored. */
  looks: readonly TrueLook[];
}

export interface CaseResult {
  id: string;
  profile: string;
  /** The eye check's quality; null when it was skipped or a point couldn't be read. */
  quality: number | null;
  passed: boolean;
  /** Frames with one face, and the share of them where a direction was claimed. */
  frames: number;
  measuredShare: number;
  /** Degrees between where the reading says and where the candidate looked, on the screen. */
  errorDegrees: { median: number; p90: number } | null;
  /** Share of measured frames on the wrong side of the screen's edge. */
  zoneError: number | null;
  /** The same without the rules for weak checks: what a check this good would claim. */
  ungatedZoneError: number | null;
  minutes: number;
  /** Reported look-aways while the candidate looked at the screen. */
  falseLookAways: number;
  /** Look-aways taken back because the candidate had moved (`look-aways.ts`). */
  takenBack: number;
  /** Long looks away that were reported, and all of them. */
  found: number;
  longLooks: number;
}

/** The scene's brightness doesn't matter beyond its mean: the rest is a normal room's. */
const frameStats = (luma: number): FrameStats => ({
  meanLuma: luma,
  stdLuma: 0.2,
  edgeEnergy: 0.08,
});
const FACE = { x: 0.37, y: 0.3, width: 0.26, height: 0.35, score: 0.95 };

const degrees = (radians: number) => (radians * 180) / Math.PI;

/** The angles from the camera's axis to a spot: positive to the candidate's left, and down. */
export function anglesTo(spot: Spot, screen: Screen): { left: number; down: number } {
  const left = (0.5 - spot.x) * screen.widthCm;
  const down = screen.cameraAboveCm + spot.y * screen.heightCm;
  return {
    left: degrees(Math.atan2(left, screen.distanceCm)),
    down: degrees(Math.atan2(down, screen.distanceCm)),
  };
}

/** The product counts a look as away only this far past an edge (`calibration.ts`'s margin):
 * between the edge and there, either answer is right. */
const MARGIN = 0.25;

/** The side a spot is on, or null in the band where either answer is right. */
export function trueDirection({ x, y }: Spot): GazeDirection | null {
  if (x >= 0 && x <= 1 && y >= 0 && y <= 1) return "center";
  if (x < -MARGIN) return "left";
  if (x > 1 + MARGIN) return "right";
  if (y > 1 + MARGIN) return "down";
  if (y < -MARGIN) return "up";
  return null;
}

/** The eye check from its frames and clicks, as the eye-check screen takes it. */
export function takeCheck(check: NonNullable<GazeCase["check"]>): Calibration | null {
  const window = new ReadingWindow();
  const taken: (PointReading | null)[] = [];
  const waiting = [...check.clicks];
  for (const frame of check.frames) {
    while (waiting[0] !== undefined && frame.t > waiting[0] + AFTER_CLICK_MS) {
      taken.push(window.median(waiting.shift() as number));
    }
    window.add(frame.t, readFrame(frame), 1);
  }
  for (const click of waiting) taken.push(window.median(click));
  const [topLeft, topRight, bottomRight, bottomLeft, centre] = taken;
  if (!topLeft || !topRight || !bottomRight || !bottomLeft || !centre) return null;
  return { corners: { topLeft, topRight, bottomRight, bottomLeft }, centre };
}

function readFrame(frame: GazeFrame): GazeReading | null {
  return clearReading(readingFromLandmarks(frame.landmarks, frame.shapes), frameStats(frame.luma));
}

function percentile(sorted: readonly number[], share: number): number {
  return sorted[Math.min(sorted.length - 1, Math.floor(share * sorted.length))] ?? 0;
}

/** What the face module would report of one interview's look-aways, as the server keeps it: one
 * episode per start, its latest phase, without the ones that were taken back. */
class Reports {
  private readonly episodes = new Map<string, CameraEvent>();
  private readonly keep = (event: CameraEvent) => this.episodes.set(event.started_at, event);
  private readonly lookAways = new LookAwayCheck(this.keep);
  private t = 0;
  private readonly engine = new SignalEngine(DEFAULT_VISION_CONFIG, {
    toServerIso: String,
    onEvent: (event) => {
      if (event.event !== "GAZE_DEVIATION") return;
      this.keep(event);
      this.lookAways.reported(event, this.t);
    },
  });

  frame(frame: GazeFrame, direction: GazeDirection | null, fitting: boolean): void {
    this.t = frame.t;
    this.engine.push({
      t: frame.t,
      faces: [FACE],
      frame: frameStats(frame.luma),
      gaze: direction,
      phone: null,
    });
    this.lookAways.look(frame.t, fitting);
  }

  end(): { counted: Span[]; takenBack: number } {
    this.engine.flush();
    this.lookAways.stop();
    const all = [...this.episodes.values()];
    const counted = all.filter((event) => !event.details.unmeasured);
    return {
      counted: counted.map((event) => {
        const start = Number(event.started_at);
        return { start, end: start + event.duration_ms };
      }),
      takenBack: all.length - counted.length,
    };
  }
}

/** Runs one person's eye check and interview through the product's code. */
export function measure(person: GazeCase): CaseResult {
  const calibration = person.check ? takeCheck(person.check) : null;
  const passed =
    calibration !== null && judge(calibration.corners, calibration.centre).verdict === "passed";
  // The app hands over only a passed check (`eye-check-store.ts`).
  const gaze = new GazeJudge(passed ? calibration : null, true);
  const reports = new Reports();
  let frames = 0;
  const errors: number[] = [];
  let index = 0;
  let measured = 0;
  let scored = 0;
  let wrong = 0;
  let ungated = 0;
  let ungatedWrong = 0;
  let away = false;
  let first = Number.NaN;
  let last = 0;
  for (const frame of person.frames) {
    if (Number.isNaN(first)) first = frame.t;
    last = frame.t;
    while ((person.looks[index]?.end ?? Number.POSITIVE_INFINITY) <= frame.t) index += 1;
    const look = person.looks[index];
    const truth = look && look.start <= frame.t ? look.at : null;
    const side = truth ? trueDirection(truth) : null;
    const reading = readFrame(frame);
    const direction = gaze.look(frame.t, reading, 1);
    frames += 1;
    reports.frame(frame, direction, gaze.fitting);
    if (direction !== null) {
      measured += 1;
      if (side !== null) {
        scored += 1;
        if (direction !== side) wrong += 1;
      }
    }
    if (!reading || !calibration) continue;
    const ungatedDirection = calibratedDirection(reading, calibration, away);
    away = ungatedDirection !== "center";
    if (side !== null) {
      ungated += 1;
      if (ungatedDirection !== side) ungatedWrong += 1;
    }
    if (truth && side === "center" && direction !== null) {
      const read = onScreen(reading, calibration);
      const said = anglesTo({ x: 1 - read.x, y: read.y }, person.screen);
      const real = anglesTo(truth, person.screen);
      errors.push(Math.hypot(said.left - real.left, said.down - real.down));
    }
  }
  const threshold = firstThreshold(DEFAULT_VISION_CONFIG.signals.GAZE_DEVIATION)?.ms ?? 0;
  const { counted, takenBack } = reports.end();
  const score = scoreIntervals(
    counted,
    person.looks
      .filter((look) => trueDirection(look.at) !== "center")
      .map(({ start, end }) => ({ start, end })),
    threshold,
  );
  errors.sort((a, b) => a - b);
  return {
    id: person.id,
    profile: person.profile,
    quality: calibration ? quality(calibration.corners, calibration.centre) : null,
    passed,
    frames,
    measuredShare: frames === 0 ? 0 : measured / frames,
    errorDegrees:
      errors.length === 0
        ? null
        : { median: percentile(errors, 0.5), p90: percentile(errors, 0.9) },
    zoneError: scored === 0 ? null : wrong / scored,
    ungatedZoneError: ungated === 0 ? null : ungatedWrong / ungated,
    minutes: (last - (Number.isNaN(first) ? last : first)) / 60_000,
    falseLookAways: score.fp,
    takenBack,
    found: score.tp,
    longLooks: score.tp + score.fn,
  };
}

export interface ProfileResult {
  profile: string;
  people: number;
  checksPassed: number;
  measuredShare: number;
  medianErrorDegrees: number | null;
  p90ErrorDegrees: number | null;
  zoneError: number | null;
  falseLookAwaysPer45Min: number;
  takenBack: number;
  found: number;
  longLooks: number;
}

/** One line of the quality table: people whose check scored at least `from` and below `to`. */
export interface QualityBand {
  from: number;
  to: number;
  people: number;
  /** The mean and the worst share of wrong answers such a check would give. */
  zoneError: number | null;
  worstZoneError: number | null;
}

export interface GazeReport {
  people: number;
  profiles: ProfileResult[];
  quality: QualityBand[];
  cases: CaseResult[];
}

const mean = (values: readonly number[]): number | null =>
  values.length === 0 ? null : values.reduce((sum, value) => sum + value, 0) / values.length;
const known = (values: readonly (number | null | undefined)[]): number[] =>
  values.filter((value): value is number => value !== null && value !== undefined);

/** Every case measured, and summed per profile and per band of the eye check's quality. */
export function measureAll(cases: Iterable<GazeCase>): GazeReport {
  const results = Array.from(cases, measure);
  const profiles = [...new Set(results.map((result) => result.profile))].map((profile) => {
    const own = results.filter((result) => result.profile === profile);
    const minutes = own.reduce((sum, result) => sum + result.minutes, 0);
    const lookAways = own.reduce((sum, result) => sum + result.falseLookAways, 0);
    return {
      profile,
      people: own.length,
      checksPassed: own.filter((result) => result.passed).length,
      measuredShare: mean(own.map((result) => result.measuredShare)) ?? 0,
      medianErrorDegrees: mean(known(own.map((result) => result.errorDegrees?.median))),
      p90ErrorDegrees: mean(known(own.map((result) => result.errorDegrees?.p90))),
      zoneError: mean(known(own.map((result) => result.zoneError))),
      falseLookAwaysPer45Min: minutes === 0 ? 0 : (lookAways / minutes) * 45,
      takenBack: own.reduce((sum, result) => sum + result.takenBack, 0),
      found: own.reduce((sum, result) => sum + result.found, 0),
      longLooks: own.reduce((sum, result) => sum + result.longLooks, 0),
    };
  });
  const bands = [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9].map((from) => {
    const to = Math.round((from + 0.1) * 10) / 10;
    const errors = known(
      results
        .filter((r) => r.quality !== null && r.quality >= from && (r.quality < to || to === 1))
        .map((r) => r.ungatedZoneError),
    );
    return {
      from,
      to,
      people: errors.length,
      zoneError: mean(errors),
      worstZoneError: errors.length === 0 ? null : Math.max(...errors),
    };
  });
  return { people: results.length, profiles, quality: bands, cases: results };
}
