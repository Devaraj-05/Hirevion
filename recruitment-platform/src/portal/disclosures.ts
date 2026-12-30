/** What an interview may collect (PRD §83) and the AI's scoring of it: the API's
 * `CONSENT_PURPOSES`, in its order. The notices page lists them, and a consent names them. */
export const DISCLOSURES = [
  "camera",
  "microphone",
  "screen",
  "audio",
  "video",
  "third_eye",
  "identity_photo",
  "identity_document",
  "transcript",
  "coding_activity",
  "system_telemetry",
  "proctoring_events",
  "ai_evaluation",
] as const;

export type Disclosure = (typeof DISCLOSURES)[number];

export function isDisclosure(value: string): value is Disclosure {
  return DISCLOSURES.some((item) => item === value);
}
