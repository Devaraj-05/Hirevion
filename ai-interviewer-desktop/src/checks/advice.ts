import { webview2Result } from "./thresholds";
import type { CheckResult } from "./types";

/** What to do about a blocked device or a silent speaker, in the words of the system the app runs
 * on. The browser build puts `browser/advice.ts` in this module's place (ADR-0164). */

const PRIVACY_SETTINGS = {
  camera: "ms-settings:privacy-webcam",
  microphone: "ms-settings:privacy-microphone",
} as const;

export function blockedAdvice(device: keyof typeof PRIVACY_SETTINGS): string {
  return `Access to the ${device} is blocked. Allow it in Windows Settings (${PRIVACY_SETTINGS[device]}), then check again.`;
}

export function speakerAdvice(): string {
  return "Check the volume and that the right speakers or headphones are selected in Windows, then play the tone again.";
}

/** What the app itself runs in. */
export const runtimeChecks = (userAgent: string): CheckResult[] => [webview2Result(userAgent)];
