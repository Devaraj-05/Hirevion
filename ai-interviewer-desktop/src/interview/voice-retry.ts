/**
 * Getting the voice back (ADR-0104): every answer is spoken, so without a voice connection there
 * is no interview. The app joins again by itself, soon at first (the candidate has two minutes to
 * rejoin), then less often; after that it stops asking the server and "Try again" is the
 * candidate's.
 */
const DELAYS_MS = [2_000, 4_000, 8_000, 15_000, 30_000] as const;

/** How long to wait before joining again after `failures` failed or dropped connections (1 for the
 * first), or null when the app stops trying by itself. */
export function retryDelay(failures: number): number | null {
  return DELAYS_MS[failures - 1] ?? null;
}

/** The server's answers that mean the interview is over: there is nothing left to rejoin. */
const OVER: readonly string[] = [
  "resume-limit-reached",
  "interview-already-taken",
  "interview-expired",
  "interview-not-available",
];

export function interviewOver(code: string): boolean {
  return OVER.includes(code);
}
