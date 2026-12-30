/**
 * Whether an interview can be taken in this browser, by what it can do and not by its name
 * (ADR-0164). Supported: Chrome, Edge and Firefox as they are now, and Safari 17 or later.
 * A phone or a tablet has no screen to share, and isn't offered.
 */

export type Refusal = "phone" | "insecure" | "missing";
export type Feature =
  | "camera"
  | "screen"
  | "recording"
  | "call"
  | "storage"
  | "keys"
  | "cookies"
  | "current";

/** What is asked of the browser, so that a test can be any of them. */
export interface Surroundings {
  secure: boolean;
  userAgent: string;
  /** `navigator.userAgentData.mobile`, where there is one. */
  mobile: boolean | null;
  touchPoints: number;
  has: Record<Feature, boolean>;
}

export interface Support {
  refusal: Refusal | null;
  missing: Feature[];
}

export function isPhone(
  about: Pick<Surroundings, "userAgent" | "mobile" | "touchPoints">,
): boolean {
  if (about.mobile) return true;
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(about.userAgent)) return true;
  // An iPad says it is a Mac; no Mac has a touch screen.
  return /Macintosh/.test(about.userAgent) && about.touchPoints > 1;
}

export function supportOf(about: Surroundings): Support {
  if (isPhone(about)) return { refusal: "phone", missing: [] };
  if (!about.secure) return { refusal: "insecure", missing: [] };
  const missing = (Object.keys(about.has) as Feature[]).filter((name) => !about.has[name]);
  return { refusal: missing.length > 0 ? "missing" : null, missing };
}

interface Hints {
  mobile?: boolean;
}

export function surroundings(): Surroundings {
  const hints = (navigator as Navigator & { userAgentData?: Hints }).userAgentData;
  const media = navigator.mediaDevices as MediaDevices | undefined;
  const has = (name: string) => name in globalThis;
  return {
    secure: globalThis.isSecureContext,
    userAgent: navigator.userAgent,
    mobile: hints?.mobile ?? null,
    touchPoints: navigator.maxTouchPoints,
    has: {
      camera: typeof media?.getUserMedia === "function",
      screen: typeof media?.getDisplayMedia === "function",
      recording: has("MediaRecorder"),
      call: has("RTCPeerConnection") && has("AudioContext"),
      storage: has("indexedDB") && has("Worker") && has("WebAssembly"),
      keys: Boolean(globalThis.crypto?.subtle) && "locks" in navigator,
      cookies: navigator.cookieEnabled,
      // `URL.canParse` came with Safari 17, Firefox 115 and Chrome 120.
      current: "canParse" in URL,
    },
  };
}

/** "Firefox 141", for the device's name in the candidate's and the recruiter's lists. */
export function browserName(userAgent: string): string {
  const found =
    /(Edg|OPR|Firefox|Chrome)\/(\d+)/.exec(userAgent.replace(/Chrome(?=.*(Edg|OPR)\/)/, "")) ??
    (/Safari\//.test(userAgent) ? /(Version)\/(\d+)/.exec(userAgent) : null);
  if (!found) return "Browser";
  const names: Record<string, string> = { Edg: "Edge", OPR: "Opera", Version: "Safari" };
  const name = found[1] ?? "";
  return `${names[name] ?? name} ${found[2]}`;
}

export function systemName(userAgent: string): string {
  if (/Windows/.test(userAgent)) return "Windows";
  if (/Macintosh|Mac OS X/.test(userAgent)) return "macOS";
  if (/CrOS/.test(userAgent)) return "ChromeOS";
  if (/Linux|X11/.test(userAgent)) return "Linux";
  return "Unknown";
}
