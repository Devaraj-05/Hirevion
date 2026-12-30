/**
 * What the interview's page in a browser may do (ADR-0164). Apart from `interview-page.ts`, which
 * serves it, so that the page's own end-to-end test runs under exactly this policy.
 */

export interface InterviewOrigins {
  /** Where the recordings are uploaded: signed links to blob storage. */
  storage: string | undefined;
  /** The media server the voice goes through (`wss://…`). */
  livekit: string | undefined;
}

/** `value`'s origin when it is a plain address of one of `protocols`: no wildcard, no path. */
function originOf(value: string | undefined, protocols: readonly string[]): string | null {
  if (!value || /[*\s;,]/.test(value)) return null;
  try {
    const url = new URL(value);
    return protocols.includes(url.protocol) && url.host ? `${url.protocol}//${url.host}` : null;
  } catch {
    return null;
  }
}

export function interviewOrigins(env: Record<string, string | undefined>): InterviewOrigins {
  const dev = env.NODE_ENV === "development";
  return {
    storage:
      env.HV_STORAGE_PUBLIC_ORIGIN ?? (dev ? "https://storage.hirevion.localhost" : undefined),
    livekit: env.HV_LIVEKIT_PUBLIC_URL || (dev ? "wss://livekit.hirevion.localhost" : undefined),
  };
}

export function interviewCsp(origins: InterviewOrigins): string {
  const connect = ["'self'"];
  const storage = originOf(origins.storage, ["https:", "http:"]);
  if (storage) connect.push(storage);
  const livekit = originOf(origins.livekit, ["wss:", "ws:"]);
  // The client asks the media server why over plain HTTP when its socket is refused.
  if (livekit) connect.push(livekit, livekit.replace(/^ws/, "http"));
  return [
    "default-src 'none'",
    // MediaPipe, which looks at the camera's picture on this computer, is WebAssembly.
    "script-src 'self' 'wasm-unsafe-eval'",
    "worker-src 'self' blob:",
    // Radix and the camera's hidden video place themselves with style attributes.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "media-src 'self' blob: mediastream:",
    "font-src 'self'",
    `connect-src ${connect.join(" ")}`,
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
  ].join("; ");
}

/** Only what an interview uses, for this page and for no frame in it. */
export const INTERVIEW_PERMISSIONS = [
  "camera=(self)",
  "microphone=(self)",
  "display-capture=(self)",
  "fullscreen=(self)",
  "screen-wake-lock=(self)",
  "autoplay=(self)",
  // `screen.isExtended`: whether there is a second screen.
  "window-management=(self)",
  "geolocation=()",
  "payment=()",
  "usb=()",
  "clipboard-read=()",
].join(", ");
