import { running } from "../checks/sound";

/** How long the microphone's recording waits for the sound output; it starts without it after. */
const WAIT_MS = 1_000;

/**
 * Keeps the computer's sound output running while the microphone is recorded, without a sound.
 *
 * Firefox takes the time of a recording from the sound output. While no page uses one it counts
 * by itself instead, and on a computer with other work it counted too slowly: of five seconds, a
 * recording held three to three and a half, and all of them with an output running (Q132).
 *
 * Resolves with what lets the output go again. A computer without one records all the same.
 */
export async function holdSoundClock(waitMs = WAIT_MS): Promise<() => void> {
  let context: AudioContext;
  try {
    context = new AudioContext();
  } catch {
    return () => undefined;
  }
  await running(context, waitMs).catch(() => {
    console.warn("recording: the sound output didn't start; the microphone is recorded without it");
  });
  return () => void context.close().catch(() => undefined);
}
