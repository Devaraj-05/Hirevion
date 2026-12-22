/**
 * Sound levels for the two meters (C8-12, ADR-0104): how loud the interviewer or the candidate is right now, read
 * from a Web Audio `AnalyserNode`'s time-domain bytes (silence is 128), smoothed so a
 * meter never jitters and never overshoots.
 */

/** Loudness from 0 (silence) to 1, from unsigned 8-bit samples centred on 128. */
export function level(samples: ArrayLike<number>): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let n = 0; n < samples.length; n += 1) {
    const value = ((samples[n] ?? 128) - 128) / 128;
    sum += value * value;
  }
  const rms = Math.sqrt(sum / samples.length);
  // Below the floor is room noise; speech sits around 0.05–0.3 RMS, so the square root lifts a
  // normal voice enough to move the meter visibly.
  const above = Math.max(0, rms - NOISE_FLOOR) / (FULL_SCALE - NOISE_FLOOR);
  return Math.min(1, Math.sqrt(above));
}

const NOISE_FLOOR = 0.02;
const FULL_SCALE = 0.35;

/** Critically damped following: `current` moves toward `target`, `tauMs` sets how quickly. */
export function follow(current: number, target: number, elapsedMs: number, tauMs = 90): number {
  if (current === target) return current;
  return current + (target - current) * (1 - Math.exp(-Math.max(0, elapsedMs) / tauMs));
}

/** Speech starts above `OPEN` and ends below `CLOSE`, so a pause between words doesn't flicker. */
export const OPEN = 0.15;
export const CLOSE = 0.05;

export function voiced(current: number, wasVoiced: boolean): boolean {
  return wasVoiced ? current >= CLOSE : current >= OPEN;
}

/** The meter's bars, each reaching its own share of the level, as meeting software draws them. */
const SHARES = [0.55, 1, 0.75, 0.4] as const;
/** What a bar keeps in silence, so the meter is there before anyone speaks. */
const REST = 0.18;

/** Each bar's height for a level, as a share of the meter's. Set straight on the bars' transforms
 * (perf, 2026-11-24): a CSS variable on the row made the browser restyle its words every frame. */
export function bars(value: number): number[] {
  return SHARES.map((share) => Math.round((REST + value * share * (1 - REST)) * 100) / 100);
}

export const BARS = SHARES.length;
