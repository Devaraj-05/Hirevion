import { BufferSource, Input, MP4, WEBM } from "mediabunny";

/** How long a recorded file plays, from its first picture or sound to the end of its last. */
export async function fileLengthMs(bytes: Uint8Array<ArrayBuffer>): Promise<number | null> {
  const input = new Input({ source: new BufferSource(bytes), formats: [MP4, WEBM] });
  const [track] = await input.getTracks();
  if (!track) return null;
  const [from, to] = [await track.getFirstTimestamp(), await track.computeDuration()];
  return to > from ? (to - from) * 1_000 : null;
}
