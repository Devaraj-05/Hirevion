import { ApiFailure } from "./failure";

/**
 * Sends a file to its signed storage URL.
 *
 * During the interview the voice comes first (Q136): a page can't slow a request down, so a file
 * is sent in pieces with a pause after each, as many bits a second as the limit allows. The pieces
 * are Azure's blocks: the same URL takes them, and the file is there once the list of them is.
 */

/** A quarter of a second at the limit: short enough for the voice not to notice. */
const PIECES_A_SECOND = 4;
const SMALLEST_PIECE = 16 * 1024;
/** Azure takes 50,000 blocks; a 50 MB file in the smallest pieces is 3,052. */
const FLOOR_KBPS = 32;

export interface BlobDeps {
  fetch: typeof fetch;
  now: () => number;
  sleep: (ms: number, signal?: AbortSignal) => Promise<void>;
  /** The most to send, in kilobits a second; null for no limit. Read again for every piece. */
  limitKbps: () => number | null;
}

export function pieceBytes(kbps: number): number {
  const second = (Math.max(FLOOR_KBPS, kbps) * 1000) / 8;
  return Math.max(SMALLEST_PIECE, Math.floor(second / PIECES_A_SECOND));
}

async function put(
  deps: BlobDeps,
  url: string,
  headers: Record<string, string>,
  body: BodyInit,
  signal?: AbortSignal,
): Promise<void> {
  let answer: Response;
  try {
    answer = await deps.fetch(url, {
      method: "PUT",
      headers,
      body,
      credentials: "omit",
      cache: "no-store",
      redirect: "error",
      referrerPolicy: "no-referrer",
      ...(signal ? { signal } : {}),
    });
  } catch (error) {
    throw new ApiFailure(0, "network", error instanceof Error ? error.message : null);
  }
  if (!answer.ok) throw new ApiFailure(answer.status, `storage-${answer.status}`);
}

function blockUrl(url: string, params: Record<string, string>): string {
  const full = new URL(url);
  for (const [name, value] of Object.entries(params)) full.searchParams.set(name, value);
  return full.toString();
}

export async function sendBlob(
  deps: BlobDeps,
  url: string,
  headers: Record<string, string>,
  bytes: Uint8Array<ArrayBuffer>,
  signal?: AbortSignal,
): Promise<void> {
  if (deps.limitKbps() === null) {
    await put(deps, url, headers, bytes, signal);
    return;
  }
  const ids: string[] = [];
  let at = 0;
  while (at < bytes.length) {
    const limit = deps.limitKbps();
    const size = limit === null ? bytes.length - at : pieceBytes(limit);
    const piece = bytes.slice(at, at + size);
    const id = btoa(String(ids.length).padStart(8, "0"));
    const began = deps.now();
    await put(deps, blockUrl(url, { comp: "block", blockid: id }), {}, piece, signal);
    ids.push(id);
    at += piece.length;
    if (limit !== null && at < bytes.length) {
      const due = (piece.length * 8) / Math.max(FLOOR_KBPS, limit);
      await deps.sleep(Math.max(0, due - (deps.now() - began)), signal);
    }
  }
  const list = ids.map((id) => `<Latest>${id}</Latest>`).join("");
  const type = headers["Content-Type"];
  await put(
    deps,
    blockUrl(url, { comp: "blocklist" }),
    type ? { "x-ms-blob-content-type": type } : {},
    `<?xml version="1.0" encoding="utf-8"?><BlockList>${list}</BlockList>`,
    signal,
  );
}
