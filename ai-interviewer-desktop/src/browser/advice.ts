import type * as App from "../checks/advice";
import { say } from "./texts";

/** Takes the place of `checks/advice.ts` in the browser build. */

export const blockedAdvice: typeof App.blockedAdvice = (device) => say(`checks.blocked.${device}`);

export const speakerAdvice: typeof App.speakerAdvice = () => say("checks.speaker");

/** WebView2 is a part of Windows that the app runs in. */
export const runtimeChecks: typeof App.runtimeChecks = () => [];
