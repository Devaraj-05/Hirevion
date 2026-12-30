/** How long the computer's sound may take to start. It is there within a few milliseconds. */
export const SOUND_START_MS = 4_000;

/** The computer has no working sound output. Named like a DOMException, for `describeMediaError`. */
export class NoSoundError extends Error {
  override readonly name = "NoSoundError";
  constructor() {
    super("the computer's sound didn't start");
  }
}

/**
 * Resolves once `context` runs. Everything a sound check does is timed by the sound output, so
 * where it doesn't work (no device, a stopped sound service) Firefox's `resume()` never answers,
 * and the check would wait for ever without a word.
 */
export async function running(
  context: Pick<AudioContext, "state" | "resume">,
  withinMs = SOUND_START_MS,
): Promise<void> {
  if (context.state === "running") return;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new NoSoundError()), withinMs);
  });
  try {
    await Promise.race([context.resume(), late]);
  } finally {
    clearTimeout(timer);
  }
}
