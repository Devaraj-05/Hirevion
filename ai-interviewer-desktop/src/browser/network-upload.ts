/**
 * The upload half of the measured network check (ADR-0110), as `network_check.rs` does it: a small
 * piece first, then pieces sized to take about a second and a half at the speed just seen. Three
 * at most, about four seconds in all.
 */

const FIRST_BYTES = 64 * 1024;
/** The server refuses more (`UPLOAD_MAX_BYTES`). */
const MAX_BYTES = 4 * 1024 * 1024;
const GROWTH = 8;
const AIM_MS = 1_500;
/** A piece that took this long says enough about the line. */
const ENOUGH_MS = 1_000;
export const PIECE_TIMEOUT_MS = 6_000;
const ROUNDS = 3;

export interface UploadSpeed {
  mbps: number;
  bytes: number;
  elapsed_ms: number;
}

/** Bytes nothing on the way can shrink. */
export function noise(length: number): Uint8Array<ArrayBuffer> {
  const bytes = new Uint8Array(length);
  // The browser fills 64 KB at a time at most.
  for (let at = 0; at < length; at += 65_536) {
    crypto.getRandomValues(bytes.subarray(at, Math.min(length, at + 65_536)));
  }
  return bytes;
}

export async function measureUpload(
  roundTripMs: number,
  now: () => number,
  /** Sends the piece; false when it didn't get through in time. */
  send: (bytes: Uint8Array<ArrayBuffer>) => Promise<boolean>,
): Promise<UploadSpeed> {
  let size = FIRST_BYTES;
  for (let round = 1; ; round += 1) {
    const began = now();
    const arrived = await send(noise(size));
    const elapsed = now() - began;
    // The answer's way back isn't the upload's time, but never call a piece free.
    const onTheLine = Math.max(elapsed - roundTripMs, elapsed / 4, 1);
    const mbps = (size * 8) / onTheLine / 1_000;
    const enough = !arrived || elapsed >= ENOUGH_MS || round >= ROUNDS || size >= MAX_BYTES;
    if (enough) return { mbps, bytes: size, elapsed_ms: Math.round(elapsed) };
    const aimed = Math.floor(((mbps * 1_000) / 8) * AIM_MS);
    size = Math.min(Math.max(aimed, FIRST_BYTES), size * GROWTH, MAX_BYTES);
  }
}
