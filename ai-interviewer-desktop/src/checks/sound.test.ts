import { describe, expect, it, vi } from "vitest";
import { describeMediaError } from "./errors";
import { NoSoundError, running } from "./sound";

describe("running", () => {
  it("doesn't ask a context that already runs", async () => {
    const resume = vi.fn(async () => undefined);
    await running({ state: "running", resume });
    expect(resume).not.toHaveBeenCalled();
  });

  it("waits for one that starts", async () => {
    await expect(running({ state: "suspended", resume: async () => undefined })).resolves.toBe(
      undefined,
    );
  });

  it("gives up where the sound never starts, and says what to do", async () => {
    const never = { state: "suspended" as const, resume: () => new Promise<void>(() => undefined) };
    const failure = await running(never, 5).catch((error: unknown) => error);
    expect(failure).toBeInstanceOf(NoSoundError);
    expect(describeMediaError(failure, "microphone")).toMatch(/speakers or headphones/);
  });
});
