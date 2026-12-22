import type { Blendshape, Point } from "../gaze";
import {
  anglesTo,
  type GazeCase,
  type GazeFrame,
  type Screen,
  type Spot,
  type TrueLook,
} from "./gaze-eval";
import { mulberry32 } from "./synthetic";

/**
 * Generated people for the gaze measurement: a head and two eyes in three dimensions that look at
 * known places, projected to the landmarks and blendshapes MediaPipe would give, with noise. The
 * geometry is real; the noise, how eyes map to blendshapes and how people behave are assumptions,
 * so this can find a wrong rule and compare two rules, but it can't say how accurate the product
 * is on real faces: `docs/evals/recording-guide.md` says how to record those.
 */

const LAPTOP: Screen = { widthCm: 34.5, heightCm: 19.4, distanceCm: 55, cameraAboveCm: 1 };
const DESK_MONITOR: Screen = { widthCm: 60, heightCm: 33.7, distanceCm: 70, cameraAboveCm: 2 };

/** How one person's face, room and behaviour differ from the typical one. */
interface Traits {
  screen: Screen;
  /** The share of a look done by turning the head; the eyes do the rest. */
  headShare: number;
  /** How far the look wanders around its target, in degrees. */
  wander: number;
  /** The landmarks' shake, as a share of the picture. */
  landmarkNoise: number;
  /** The eye blendshapes' shake, and how much of the eyes' vertical look they show. */
  eyeNoise: number;
  verticalGain: number;
  /** Degrees between where the two eyes point. */
  squint: number;
  /** An eye that stays closed or covered. */
  oneEye: boolean;
  /** Share of frames where one lens reflects and its eye is read wrongly. */
  glare: number;
  luma: number;
  /** How far a point's look may be from the point itself, as a share of the way to anywhere on
   * the screen (0 looks at every point); null when the check was skipped. */
  careless: number | null;
  /** Moves their chair (cm to their left) and tilts the lid (degrees) this far into it. */
  moves: { atShare: number; chairCm: number; lidDegrees: number } | null;
  /** How long a long look away lasts, in ms: from, to. */
  longLook: readonly [number, number];
}

const TYPICAL: Traits = {
  screen: LAPTOP,
  headShare: 0.4,
  wander: 0.8,
  landmarkNoise: 0.0006,
  eyeNoise: 0.02,
  verticalGain: 0.8,
  squint: 0,
  oneEye: false,
  glare: 0,
  luma: 0.45,
  careless: 0,
  moves: null,
  longLook: [13_000, 25_000],
};

/** The people measured. */
export const PROFILES: Readonly<Record<string, Partial<Traits>>> = {
  typical: {},
  "reads elsewhere for a minute": { longLook: [40_000, 70_000] },
  "large monitor": { screen: DESK_MONITOR },
  "moves the eyes only": { headShare: 0.05 },
  "turns the head": { headShare: 0.9 },
  glasses: { eyeNoise: 0.05, verticalGain: 0.6, glare: 0.1 },
  "dim room": { luma: 0.22, landmarkNoise: 0.0015, eyeNoise: 0.05 },
  "slight squint": { squint: 8 },
  "dark room": { luma: 0.1, landmarkNoise: 0.003, eyeNoise: 0.15 },
  "one eye": { oneEye: true },
  squint: { squint: 22 },
  "hurried eye check": { careless: 0.35 },
  "careless eye check": { careless: 0.85 },
  "no eye check": { careless: null },
  "leans after the check": { moves: { atShare: 0.3, chairCm: 6, lidDegrees: 2 } },
  "moves after the check": { moves: { atShare: 0.3, chairCm: 25, lidDegrees: 12 } },
};

/** Profiles for which "not measured" is the only right answer. */
export const NEVER_MEASURED: readonly string[] = ["dark room", "one eye", "squint", "no eye check"];

const EVERY_MS = 150;
/** An eye turned this far reads as a full blendshape. */
const FULL_LOOK_DEGREES = 35;
const radians = (degrees: number) => (degrees * Math.PI) / 180;
const clamp = (value: number) => Math.min(1, Math.max(0, value));

// The head's points in cm from its middle: x to the candidate's left, y down, z to the camera.
const HEAD: readonly (readonly [index: number, x: number, y: number, z: number])[] = [
  [1, 0, 3.5, 10.5],
  [234, -7, 2, 1],
  [454, 7, 2, 1],
  [33, -4.5, 0, 7],
  [263, 4.5, 0, 7],
  [152, 0, 10.5, 6.5],
];

function normal(random: () => number): number {
  return Math.sqrt(-2 * Math.log(1 - random())) * Math.cos(2 * Math.PI * random());
}

/** Where the head is, against where it was at the eye check. */
interface Seat {
  chairCm: number;
  lidDegrees: number;
}
const SEATED: Seat = { chairCm: 0, lidDegrees: 0 };

/** The frame of a person looking at `spot`, their head doing `share` of the turn. */
function frameAt(
  t: number,
  spot: Spot,
  share: number,
  blink: boolean,
  traits: Traits,
  seat: Seat,
  random: () => number,
): GazeFrame {
  const target = anglesTo(
    { x: spot.x + seat.chairCm / traits.screen.widthCm, y: spot.y },
    traits.screen,
  );
  const left = target.left + normal(random) * traits.wander * 0.5;
  const down = target.down + normal(random) * traits.wander * 0.5;
  const yaw = radians(left * share);
  // The lid's tilt turns the camera, which the picture shows as the head turning the other way.
  const pitch = radians(down * share + seat.lidDegrees);
  const landmarks: Point[] = [];
  for (const [index, x, y, z] of HEAD) {
    const turnedX = x * Math.cos(yaw) + z * Math.sin(yaw);
    const depth = -x * Math.sin(yaw) + z * Math.cos(yaw);
    const turnedY = y * Math.cos(pitch) + depth * Math.sin(pitch);
    const near = -y * Math.sin(pitch) + depth * Math.cos(pitch);
    const away = traits.screen.distanceCm - near;
    landmarks[index] = {
      x: 0.5 + (0.9 * (turnedX + seat.chairCm)) / away + normal(random) * traits.landmarkNoise,
      y: 0.45 + (1.6 * turnedY) / away + normal(random) * traits.landmarkNoise,
    };
  }
  const eyesLeft = left * (1 - share);
  const eyesDown = (down * (1 - share) * traits.verticalGain) / FULL_LOOK_DEGREES;
  const noise = () => normal(random) * traits.eyeNoise;
  const leftEye = (eyesLeft + traits.squint / 2) / FULL_LOOK_DEGREES + noise();
  const rightEye = (eyesLeft - traits.squint / 2) / FULL_LOOK_DEGREES + noise();
  const glared = random() < traits.glare ? (random() - 0.5) * 1.6 : 0;
  const shapes: Record<string, number> = {
    eyeLookOutLeft: clamp(leftEye + glared),
    eyeLookInLeft: clamp(-leftEye - glared),
    eyeLookInRight: clamp(rightEye),
    eyeLookOutRight: clamp(-rightEye),
    eyeLookDownLeft: clamp(eyesDown + noise() + (blink ? 0.5 : 0)),
    eyeLookDownRight: clamp(eyesDown + noise() + (blink ? 0.5 : 0)),
    eyeLookUpLeft: clamp(-eyesDown + noise()),
    eyeLookUpRight: clamp(-eyesDown + noise()),
    eyeBlinkLeft: traits.oneEye ? 0.95 : blink ? 0.95 : clamp(0.1 + noise()),
    eyeBlinkRight: blink ? 0.95 : clamp(0.1 + noise()),
  };
  return {
    t,
    landmarks,
    shapes: Object.entries(shapes).map(
      ([categoryName, score]): Blendshape => ({ categoryName, score }),
    ),
    luma: traits.luma,
  };
}

/** Frames of a series of looks, with a blink every few seconds. */
function* film(
  looks: readonly TrueLook[],
  traits: Traits,
  random: () => number,
  seatAt: (t: number) => Seat = () => SEATED,
): Generator<GazeFrame> {
  let blinkAt = 2_000 + random() * 3_000;
  for (const look of looks) {
    const share = clamp(traits.headShare + normal(random) * 0.08);
    for (let t = look.start; t < look.end; t += EVERY_MS) {
      const blink = t >= blinkAt && t < blinkAt + 200;
      if (t >= blinkAt + 200) blinkAt = t + 2_000 + random() * 4_000;
      yield frameAt(t, look.at, share, blink, traits, seatAt(t), random);
    }
  }
}

const POINTS: readonly Spot[] = [
  { x: 0.03, y: 0.05 },
  { x: 0.97, y: 0.05 },
  { x: 0.97, y: 0.95 },
  { x: 0.03, y: 0.95 },
  { x: 0.5, y: 0.5 },
];
const POINT_MS = 1_500;

/** The eye check: a look at each point, clicked near its end. A careless one clicks a point while
 * looking somewhere on the way to it. */
function eyeCheck(traits: Traits, random: () => number): NonNullable<GazeCase["check"]> {
  const looks = POINTS.map((point, index): TrueLook => {
    const lazy = random() * (traits.careless ?? 0);
    const start = index * POINT_MS;
    return {
      start,
      end: start + POINT_MS,
      at: {
        x: point.x + (random() - point.x) * lazy,
        y: point.y + (random() - point.y) * lazy,
      },
    };
  });
  return {
    frames: Array.from(film(looks, traits, random)),
    clicks: looks.map((look) => look.end - 450),
  };
}

/** Looks away long enough to report, among them: notes on the desk, a second screen, a phone. */
const AWAY: readonly Spot[] = [
  { x: -0.7, y: 0.6 },
  { x: 1.8, y: 0.4 },
  { x: 0.4, y: 2 },
  { x: 0.6, y: -1.1 },
];

/** An interview: mostly the screen, a short glance away every half a minute or so (thinking), and
 * a long look away about every eleven minutes. */
function interview(minutes: number, traits: Traits, random: () => number): TrueLook[] {
  const [shortest, longest] = traits.longLook;
  const looks: TrueLook[] = [];
  const end = minutes * 60_000;
  let t = 0;
  let glanceAt = 15_000 + random() * 30_000;
  let longAt = Math.min(5, minutes / 2) * 60_000;
  let next = Math.floor(random() * AWAY.length);
  const add = (at: Spot, ms: number) => {
    const length = Math.round(ms / EVERY_MS) * EVERY_MS;
    looks.push({ start: t, end: t + length, at });
    t += length;
  };
  while (t < end) {
    if (t >= longAt) {
      add(AWAY[next % AWAY.length] as Spot, shortest + random() * (longest - shortest));
      next += 1;
      longAt = t + (9 + random() * 4) * 60_000;
    } else if (t >= glanceAt) {
      add(AWAY[Math.floor(random() * AWAY.length)] as Spot, 800 + random() * 4_000);
      glanceAt = t + 15_000 + random() * 40_000;
    } else {
      // The question's words, the interviewer's picture, the clock: anywhere on the screen.
      add({ x: random(), y: random() }, 600 + random() * 3_000);
    }
  }
  return looks;
}

export interface PeopleOptions {
  /** People per profile, and minutes of interview each. */
  each?: number;
  minutes?: number;
  seed?: number;
  profiles?: readonly string[];
}

/** The generated people, one at a time (their frames are made as they're read). */
export function* people(options: PeopleOptions = {}): Generator<GazeCase> {
  const { each = 5, minutes = 45, seed = 57, profiles = Object.keys(PROFILES) } = options;
  for (const profile of profiles) {
    const traits: Traits = { ...TYPICAL, ...PROFILES[profile] };
    for (let person = 0; person < each; person += 1) {
      const random = mulberry32(seed * 1_009 + person * 31 + profile.length * 7);
      const looks = interview(minutes, traits, random);
      const moves = traits.moves;
      const seatAt = (t: number): Seat =>
        moves && t >= moves.atShare * minutes * 60_000
          ? { chairCm: moves.chairCm, lidDegrees: moves.lidDegrees }
          : SEATED;
      yield {
        id: `${profile} ${person + 1}`,
        profile,
        screen: traits.screen,
        check: traits.careless === null ? null : eyeCheck(traits, random),
        frames: film(looks, traits, random, seatAt),
        looks,
      };
    }
  }
}
