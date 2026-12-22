/**
 * The one page before the interview (product owner, 2026-11-16): the Terms and
 * Conditions, camera and microphone, the system check, the phone, then the eye check (C8-16, owner
 * 2026-12-02), each opening once the one before it is done, and Start once all of them are.
 * The eye check isn't asked of a candidate approved for relaxed gaze or assistive technology
 * (C8-42): gaze is then judged without a calibration, as after a failed check.
 */

export type StepId = "terms" | "devices" | "checks" | "phone" | "eyes";
export type StepState = "done" | "active" | "locked";
export type PhoneMode = "off" | "optional" | "required";

/** What the candidate has finished. `phone` is also true for an optional phone they skipped. */
export type Done = Record<StepId, boolean>;

/** The terms come first (C8-43): nothing looks at the candidate's camera, computer or apps before
 * they know what is recorded and have agreed. */
const ORDER: readonly StepId[] = ["terms", "devices", "checks", "phone", "eyes"];

/** The accommodations that take the eye check away. */
const NO_EYE_CHECK: readonly string[] = ["relaxed_gaze", "assistive_technology"];

/** Whether the eye check is asked, from the interview's approved accommodations. */
export function eyeCheckAsked(approved: readonly string[]): boolean {
  return !approved.some((kind) => NO_EYE_CHECK.includes(kind));
}

export function steps(
  done: Done,
  phone: PhoneMode,
  eyes = true,
): { id: StepId; state: StepState }[] {
  const shown = ORDER.filter(
    (id) => (id !== "phone" || phone !== "off") && (id !== "eyes" || eyes),
  );
  let open = false;
  return shown.map((id) => {
    if (!open && done[id]) return { id, state: "done" };
    if (open) return { id, state: "locked" };
    open = true;
    return { id, state: "active" };
  });
}

export function readyToStart(done: Done, phone: PhoneMode, eyes = true): boolean {
  return steps(done, phone, eyes).every((step) => step.state === "done");
}
