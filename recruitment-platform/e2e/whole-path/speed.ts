import { pbkdf2Sync } from "node:crypto";

/** What this piece of work takes on the development PC when nothing else runs. */
const USUAL_MS = 70;
const MOST = 5;
const seen: number[] = [];

/**
 * How much slower this computer is now than a quiet one: a fixed piece of work, timed. The limits
 * of the steps follow it, so a busy PC makes the run longer and never makes it skip a step. The
 * slowest of the last few looks counts, because what slows a page comes and goes.
 */
export function slower(): number {
  const began = performance.now();
  pbkdf2Sync("hirevion", "whole path", 100_000, 32, "sha256");
  seen.push((performance.now() - began) / USUAL_MS);
  if (seen.length > 5) seen.shift();
  return Math.min(MOST, Math.max(1, ...seen));
}

/** `seconds` on a quiet computer, in milliseconds on this one now. */
export const patience = (seconds: number): number => Math.round(1_000 * seconds * slower());
