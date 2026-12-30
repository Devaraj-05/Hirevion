import { useEffect, useRef } from "react";
import { grabJpeg } from "../interview/frame";
import { commands, type InterviewState, isCommandError } from "../native/commands";
import { toBase64 } from "./picture";
import { nextStill, type Taken, totalSeconds } from "./stills";

/** Refusals that no later still would change. */
const NO_MORE = ["photo-not-asked", "interview-not-running", "identity-key-missing"];
const RETRY_MS = 30_000;

/**
 * Sends the interview's stills while it runs. It never disturbs the interview: a still that can't
 * be taken or sent is tried again later, and the person who compares sees which ones there are.
 */
export function useStills(
  interviewId: string,
  state: InterviewState,
  remaining: number,
  camera: () => MediaStreamTrack | null,
): void {
  const taken = useRef<Taken>({});
  const busyUntil = useRef(0);
  const over = useRef(false);
  const total = totalSeconds(state.started_at, state.deadline_at);
  const wanted = state.identity_stills === true && state.status === "in_progress";

  useEffect(() => {
    if (!wanted || over.current || Date.now() < busyUntil.current) return;
    const elapsed = total - remaining;
    const still = nextStill(elapsed, total, taken.current);
    const track = still ? camera() : null;
    if (!still || track?.readyState !== "live") return;
    busyUntil.current = Date.now() + RETRY_MS;
    void grabJpeg(track)
      .then((jpeg) => commands.identityPhoto(interviewId, { kind: still, image: toBase64(jpeg) }))
      .then(() => {
        taken.current = { ...taken.current, [still]: elapsed };
      })
      .catch((failure: unknown) => {
        if (isCommandError(failure) && NO_MORE.includes(failure.code)) over.current = true;
        console.warn(`identity check: the ${still} picture wasn't sent`, failure);
      });
  }, [wanted, remaining, total, interviewId, camera]);
}
