/**
 * The small sum a browser does before an application is sent (ADR-0151): it costs one person a
 * second or two, unseen, and someone sending thousands of forms a great deal. It takes the place
 * of a puzzle or another company's tracker. `<ticket>:<n>` must hash to `bits` leading zero bits.
 */

const BATCH = 256;

export function leadingZeroBits(hash: Uint8Array): number {
  let bits = 0;
  for (const byte of hash) {
    if (byte === 0) {
      bits += 8;
      continue;
    }
    return bits + Math.clz32(byte) - 24;
  }
  return bits;
}

/** The answer, or "" where the browser can't work it out: the API then takes fewer forms. */
export async function solve(ticket: string, bits: number, signal?: AbortSignal): Promise<string> {
  const subtle = globalThis.crypto?.subtle;
  if (!subtle) return "";
  const encoder = new TextEncoder();
  const most = 2 ** bits * 32;
  for (let start = 0; start < most; start += BATCH) {
    if (signal?.aborted) return "";
    const hashes = await Promise.all(
      Array.from({ length: BATCH }, (_, index) =>
        subtle.digest("SHA-256", encoder.encode(`${ticket}:${start + index}`)),
      ),
    );
    const found = hashes.findIndex((hash) => leadingZeroBits(new Uint8Array(hash)) >= bits);
    if (found >= 0) return String(start + found);
  }
  return "";
}

export function pause(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
